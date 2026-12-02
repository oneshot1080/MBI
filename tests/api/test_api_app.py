"""Unit and integration tests for MBI Starlette REST API."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from api.app import app
from ui._lib.incident_feed import IncidentCard
from ui._lib.report_generator.contracts import ScrapedArticle, VulnerabilityReportData


class AsgiResponse:
    def __init__(self, status: int, headers: dict[str, str], body: bytes):
        self.status_code = status
        self.headers = headers
        self.content = body
        try:
            self.text = body.decode("utf-8")
        except UnicodeDecodeError:
            self.text = ""

    def json(self) -> Any:
        return json.loads(self.text)


class AsgiClient:
    """Zero-dependency asynchronous test client for Starlette ASGI application."""

    def __init__(self, asgi_app: Any) -> None:
        self.app = asgi_app

    async def request(
        self,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
        json_data: Any = None,
        headers: dict[str, str] | None = None,
    ) -> AsgiResponse:
        req_headers = {
            "host": "testserver",
            "content-type": "application/json",
            **(headers or {}),
        }

        body = b""
        if json_data is not None:
            body = json.dumps(json_data).encode("utf-8")

        raw_headers = [
            (k.lower().encode("latin1"), v.encode("latin1")) for k, v in req_headers.items()
        ]

        query_str = ""
        if params:
            from urllib.parse import urlencode

            query_str = urlencode(params)

        if "?" in path:
            path_part, qs_part = path.split("?", 1)
            path = path_part
            if not query_str:
                query_str = qs_part

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method.upper(),
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": query_str.encode("utf-8"),
            "headers": raw_headers,
            "server": ("testserver", 80),
        }

        response_meta: dict[str, Any] = {}
        response_body: list[bytes] = []
        body_sent = False

        async def receive() -> dict[str, Any]:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                response_meta["status"] = message["status"]
                response_meta["headers"] = {
                    k.decode("latin1"): v.decode("latin1") for k, v in message.get("headers", [])
                }
            elif message["type"] == "http.response.body":
                response_body.append(message.get("body", b""))

        await self.app(scope, receive, send)
        return AsgiResponse(
            response_meta.get("status", 500),
            response_meta.get("headers", {}),
            b"".join(response_body),
        )

    async def get(self, path: str, params: dict[str, str] | None = None) -> AsgiResponse:
        return await self.request("GET", path, params=params)

    async def post(self, path: str, json: Any = None) -> AsgiResponse:
        return await self.request("POST", path, json_data=json)

    async def put(self, path: str, json: Any = None) -> AsgiResponse:
        return await self.request("PUT", path, json_data=json)

    async def delete(
        self,
        path: str,
        params: dict[str, str] | None = None,
        json: Any = None,
    ) -> AsgiResponse:
        return await self.request("DELETE", path, params=params, json_data=json)


@pytest.fixture
def client() -> AsgiClient:
    return AsgiClient(app)


@pytest.mark.asyncio
async def test_health_check(client: AsgiClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "mbi-admin-api"

@pytest.mark.asyncio
async def test_realtime_status_endpoint(client: AsgiClient) -> None:
    response = await client.get("/api/realtime/status")
    assert response.status_code == 200
    data = response.json()
    assert "active" in data
    assert "workers" in data
    assert "uncertain_radar" in data


@pytest.mark.asyncio
async def test_uncertain_radar_endpoint(client: AsgiClient) -> None:
    response = await client.get("/api/realtime/uncertain-radar")
    assert response.status_code == 200
    data = response.json()
    assert "active" in data
    assert "radar" in data


@pytest.mark.asyncio
async def test_uncertain_radar_manual_scan_works_without_realtime_manager(client: AsgiClient) -> None:
    response = await client.post("/api/realtime/uncertain-radar/scan", json={"profile_id": "mti"})
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["mode"] == "manual"
    assert "radar" in data


@pytest.mark.asyncio
async def test_operations_specs(client: AsgiClient) -> None:
    response = await client.get("/api/operations/specs")
    assert response.status_code == 200
    data = response.json()
    assert "operations" in data
    keys = [op["key"] for op in data["operations"]]
    assert "status" in keys
    assert "validate" in keys
    assert "probe-delivery" in keys


@pytest.mark.asyncio
async def test_local_operations_hide_linux_scripts_and_schedule(
    client: AsgiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MBI_LOCAL_MANUAL_ONLY", "1")

    specs = await client.get("/api/operations/specs")
    profile_operations = await client.get("/api/profiles/mti/operations")

    assert specs.status_code == 200
    assert profile_operations.status_code == 200
    assert all(operation["executor"] == "cli" for operation in specs.json()["operations"])
    assert all(operation["executor"] == "cli" for operation in profile_operations.json()["operations"])
    assert profile_operations.json()["scheduled"] == []


@pytest.mark.asyncio
async def test_operations_jobs_list(client: AsgiClient) -> None:
    response = await client.get("/api/operations/jobs")
    assert response.status_code == 200
    data = response.json()
    assert "jobs" in data
    assert isinstance(data["jobs"], list)


def test_profile_timer_status_returns_empty_in_local_runtime() -> None:
    from api.routes.operations import _profile_timer_status

    assert _profile_timer_status("mti") == []


@pytest.mark.asyncio
async def test_profile_endpoint_never_defaults_to_mti(client: AsgiClient) -> None:
    response = await client.get("/api/incidents")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_legacy_config_endpoint_requires_profile_id(client: AsgiClient) -> None:
    response = await client.get("/api/config/files")
    assert response.status_code == 400
    assert "profile_id" in response.json()["error"]


@pytest.mark.asyncio
async def test_config_api_never_returns_secret_values(client: AsgiClient) -> None:
    response = await client.get("/api/profiles/mti/config")
    assert response.status_code == 200
    assert "bot_token_value" not in response.text
    secrets = response.json()["secrets"]
    assert "MTI_BOT_TOKEN" in secrets
    assert secrets["MTI_BOT_TOKEN"] in {"configured", "missing"}

    sni_response = await client.get("/api/profiles/sni/config")
    assert sni_response.status_code == 200
    sni_names = [f["name"] for f in sni_response.json()["files"]]
    assert sni_names == ["settings.toml", "profile.toml"]
    for file in sni_response.json()["files"]:
        assert file["form_schema"]["parameters"]


@pytest.mark.asyncio
async def test_operations_run_validation(client: AsgiClient) -> None:
    # Missing key
    resp1 = await client.post("/api/operations/run", json={})
    assert resp1.status_code == 400

    # Missing profile_id
    resp_no_prof = await client.post("/api/operations/run", json={"key": "validate"})
    assert resp_no_prof.status_code == 400
    assert "Profile ID is required" in resp_no_prof.json()["error"]

    # Nonexistent key
    resp2 = await client.post(
        "/api/operations/run", json={"key": "invalid-op", "profile_id": "mti"}
    )
    assert resp2.status_code == 404

    # Confirmation required operation without confirmation
    resp3 = await client.post(
        "/api/operations/run",
        json={"key": "run", "profile_id": "mti", "confirmed": False},
    )
    assert resp3.status_code == 400
    assert "Confirmation is required" in resp3.json()["error"]


@pytest.mark.asyncio
async def test_profiles_endpoints(client: AsgiClient) -> None:
    response = await client.get("/api/profiles")
    assert response.status_code == 200
    data = response.json()
    assert "profiles" in data
    profile_ids = [p["id"] for p in data["profiles"]]
    assert "mti" in profile_ids
    assert "sni" in profile_ids

    # Get single profile
    resp_mti = await client.get("/api/profiles/mti")
    assert resp_mti.status_code == 200
    mti = resp_mti.json()["profile"]
    assert mti["id"] == "mti"
    assert mti["config_state"] in {"enabled", "disabled"}
    assert mti["runtime_state"] in {"active", "inactive", "unknown"}
    assert mti["deployment_state"] in {"applied", "pending", "unknown"}
    assert mti["mode"] == "realtime"
    assert mti["analyzer"]["vendor"] in {"api", "fallback", "composite"}
    assert "API Analyzer" in mti["analyzer"]["model"] or mti["analyzer"]["model"] in {"gpt-5.6-luna", "gemini-3.8-flash-high"}
    assert mti["schedule"]["trigger_interval_minutes"] == 60
    assert Path(mti["runtime"]["database"]).name in ("state.sqlite", "mti-state.sqlite")
    assert "effective_source_channel" in mti["metrics"]

    # Cannot delete profile without confirmation
    resp_del = await client.delete("/api/profiles/mti")
    assert resp_del.status_code == 400
    assert "Confirmation is required" in resp_del.json()["error"]


@pytest.mark.asyncio
async def test_profile_create_and_delete_lifecycle(
    client: AsgiClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import api.profile_transactions as transactions
    import api.routes.config as config_routes
    import api.routes.profiles as profile_routes

    project_root = tmp_path
    profiles_dir = project_root / "config" / "profiles"
    profiles_dir.mkdir(parents=True)
    shutil.copytree(
        Path(__file__).resolve().parents[2] / "config" / "templates" / "profile",
        project_root / "config" / "templates" / "profile",
    )
    subprocess.run(["git", "init"], cwd=project_root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=project_root, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.invalid"],
        cwd=project_root,
        check=True,
    )
    monkeypatch.setattr(profile_routes, "_PROJECT_ROOT", project_root)
    monkeypatch.setattr(profile_routes, "_PROFILES_DIR", profiles_dir)
    monkeypatch.setattr(config_routes, "_PROJECT_ROOT", project_root)
    monkeypatch.setattr(config_routes, "_PROFILES_DIR", profiles_dir)
    monkeypatch.setattr(transactions.shutil, "which", lambda _: None)

    gamma_dir = profiles_dir / "gamma"
    try:
        create_resp = await client.post(
            "/api/profiles",
            json={
                "id": "gamma",
                "name": "Gamma Profile",
                "domain": "Threat Intelligence",
                "description": "Test profile gamma",
                "enabled": False,
            },
        )
        assert create_resp.status_code == 201
        assert create_resp.json()["profile"]["id"] == "gamma"
        assert create_resp.json()["profile"]["enabled"] is False

        update_resp = await client.put(
            "/api/profiles/gamma",
            json={
                "name": "Gamma Updated",
                "domain": "Service Intelligence",
                "description": "Updated gamma",
                "enabled": True,
            },
        )
        assert update_resp.status_code == 200
        updated = update_resp.json()["profile"]
        assert updated["id"] == "gamma"
        assert updated["name"] == "Gamma Updated"
        assert updated["enabled"] is True

        config_resp = await client.get("/api/profiles/gamma/config")
        assert config_resp.status_code == 200
        file_names = [item["name"] for item in config_resp.json()["files"]]
        assert "settings.toml" in file_names
        assert "profile.toml" in file_names
        assert "rules.toml" not in file_names
        settings_item = next(
            item for item in config_resp.json()["files"] if item["name"] == "settings.toml"
        )
        mode = next(
            item for item in settings_item["form_schema"]["parameters"] if item["key"] == "service.mode"
        )
        assert mode["control_type"] == "select"
        assert mode["options"] == ["triggered", "realtime"]

        typed_update = await client.put(
            "/api/profiles/gamma/config",
            json={"filename": "settings.toml", "parameters": {"service.mode": "realtime"}},
        )
        assert typed_update.status_code == 200, typed_update.json()
        assert 'mode = "realtime"' in (gamma_dir / "settings.toml").read_text(encoding="utf-8")

        invalid_update = await client.put(
            "/api/profiles/gamma/config",
            json={"filename": "settings.toml", "parameters": {"service.mode": "invalid"}},
        )
        assert invalid_update.status_code == 400

        preflight = await client.get("/api/profiles/gamma/delete-preflight")
        assert preflight.status_code == 200
        assert preflight.json()["exists"] is True
        assert preflight.json()["backup_directory"].endswith(".profile-backups")

        # Verify it exists in profiles list
        list_resp = await client.get("/api/profiles")
        assert any(p["id"] == "gamma" for p in list_resp.json()["profiles"])

        # Delete with confirmation
        del_resp = await client.delete("/api/profiles/gamma?confirmed=true")
        assert del_resp.status_code == 200
        assert "deleted successfully" in del_resp.json()["message"]

        # Verify gone
        list_after = await client.get("/api/profiles")
        assert not any(p["id"] == "gamma" for p in list_after.json()["profiles"])
    finally:
        if gamma_dir.exists():
            shutil.rmtree(gamma_dir, ignore_errors=True)


@pytest.mark.asyncio
async def test_telemetry_endpoint(client: AsgiClient) -> None:
    response = await client.get("/api/telemetry", params={"profile_id": "mti"})
    assert response.status_code == 200
    data = response.json()
    assert data["active_profile"] == "mti"
    assert "profile_metrics" in data
    assert "profiles_summary" in data
    assert data["total_incidents"] == data["source_and_vendor"]["total_incidents"]


@pytest.mark.asyncio
async def test_incidents_endpoint(client: AsgiClient) -> None:
    response = await client.get("/api/profiles/mti/incidents", params={"limit": "10"})
    assert response.status_code == 200
    data = response.json()
    assert "incidents" in data
    assert isinstance(data["incidents"], list)


@pytest.mark.asyncio
async def test_rules_endpoints(client: AsgiClient) -> None:
    response = await client.get("/api/profiles/mti/rules")
    assert response.status_code == 200
    data = response.json()
    assert "rules" in data
    assert "catalogs" in data
    assert "priorities" in data
    assert {"id", "priority", "description"} == set(data["rule_schema"]["required"])
    assert any(
        field["key"] == "cvss_min" and field["kind"] == "number"
        for field in data["rule_schema"]["fields"]
    )

    # Raw rules
    resp_raw = await client.get("/api/profiles/mti/rules/raw")
    assert resp_raw.status_code == 200
    assert "raw_content" in resp_raw.json()


@pytest.mark.asyncio
async def test_profile_rules_lifecycle_and_catalog_update(
    client: AsgiClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import api.profile_transactions as transactions
    import api.routes.rules as rules_routes

    profiles_dir = tmp_path / "config" / "profiles"
    profiles_dir.mkdir(parents=True)
    shutil.copytree(
        Path(__file__).resolve().parents[2] / "config" / "templates" / "profile",
        tmp_path / "config" / "templates" / "profile",
    )
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.invalid"], cwd=tmp_path, check=True
    )
    monkeypatch.setattr(rules_routes, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(rules_routes, "_PROFILES_DIR", profiles_dir)
    monkeypatch.setattr(transactions.shutil, "which", lambda _: None)
    transactions.ProfileConfigTransaction(tmp_path).create_profile(
        "gamma", "Gamma", "Testing", "Rules lifecycle", enabled=False
    )

    add = await client.post(
        "/api/profiles/gamma/rules/entry",
        json={"id": "new-rule", "priority": "high", "description": "New rule"},
    )
    assert add.status_code == 201, add.json()
    assert add.json()["deployment_state"] in {"applied_locally", "pending"}

    update = await client.put(
        "/api/profiles/gamma/rules/entry/new-rule",
        json={"description": "Updated rule", "enabled": False},
    )
    assert update.status_code == 200

    catalog = await client.put(
        "/api/profiles/gamma/rules/catalog",
        json={"name": "tracked_entities", "items": ["Telegram", "Codex"]},
    )
    assert catalog.status_code == 200
    assert catalog.json()["catalog_name"] == "tracked_entities"

    # Add catalog POST
    add_cat = await client.post(
        "/api/profiles/gamma/rules/catalog",
        json={"name": "finance_banks", "items": ["VCB", "TCB"]},
    )
    assert add_cat.status_code == 201, add_cat.json()
    assert add_cat.json()["catalog_name"] == "finance_banks"

    # Duplicate catalog creation returns 400
    dup_cat = await client.post(
        "/api/profiles/gamma/rules/catalog",
        json={"name": "finance_banks", "items": ["BIDV"]},
    )
    assert dup_cat.status_code == 400

    # Rename catalog via PUT with new_name
    ren_cat = await client.put(
        "/api/profiles/gamma/rules/catalog/finance_banks",
        json={"name": "finance_banks", "new_name": "banking_institutions", "items": ["VCB", "TCB", "MBB"]},
    )
    assert ren_cat.status_code == 200
    assert ren_cat.json()["catalog_name"] == "banking_institutions"

    # Verify catalogs in get_rules
    rules_resp = await client.get("/api/profiles/gamma/rules")
    assert rules_resp.status_code == 200
    catalogs_data = rules_resp.json()["catalogs"]
    assert "banking_institutions" in catalogs_data
    assert "finance_banks" not in catalogs_data
    assert catalogs_data["banking_institutions"] == ["VCB", "TCB", "MBB"]

    # Delete catalog via DELETE
    del_cat = await client.delete("/api/profiles/gamma/rules/catalog/banking_institutions")
    assert del_cat.status_code == 200
    assert del_cat.json()["catalog_name"] == "banking_institutions"

    # Verify catalog is gone
    rules_resp2 = await client.get("/api/profiles/gamma/rules")
    assert "banking_institutions" not in rules_resp2.json()["catalogs"]

    # Delete non-existent catalog returns 400
    del_cat_404 = await client.delete("/api/profiles/gamma/rules/catalog/banking_institutions")
    assert del_cat_404.status_code == 400

    delete = await client.delete("/api/profiles/gamma/rules/entry/new-rule")
    assert delete.status_code == 200


@pytest.mark.asyncio
async def test_config_endpoints(client: AsgiClient) -> None:
    response = await client.get("/api/config/files", params={"profile_id": "mti"})
    assert response.status_code == 200
    data = response.json()
    assert "files" in data
    file_names = [f["name"] for f in data["files"]]
    assert (
        "config/production.toml" in file_names
        or "production.toml" in file_names
        or len(file_names) > 0
    )


@pytest.mark.asyncio
async def test_docs_endpoints(client: AsgiClient) -> None:
    response = await client.get("/api/docs/list")
    assert response.status_code == 200
    data = response.json()
    assert "docs" in data
    paths = [d["path"] for d in data["docs"]]
    assert any("architecture.md" in p for p in paths)

    # Get single doc
    resp_doc = await client.get("/api/docs/file", params={"path": "architecture.md"})
    assert resp_doc.status_code == 200
    assert "content" in resp_doc.json()


@pytest.mark.asyncio
async def test_reports_endpoints(client: AsgiClient) -> None:
    # Scrape raw text
    resp_scrape = await client.post(
        "/api/reports/scrape",
        json={"text": "This is a security advisory about CVE-2026-9999 affecting OpenSSL."},
    )
    assert resp_scrape.status_code == 200
    data_scrape = resp_scrape.json()
    assert "raw_text" in data_scrape
    assert len(data_scrape["paragraphs"]) > 0

    # Draft vulnerability report
    resp_draft = await client.post(
        "/api/reports/draft",
        json={
            "type": "vulnerability",
            "text": "OpenSSL released a patch for CVE-2026-9999 remote code execution flaw.",
            "title": "Advisory OpenSSL",
        },
    )
    assert resp_draft.status_code == 200
    data_draft = resp_draft.json()
    assert data_draft["type"] == "vulnerability"
    assert "report" in data_draft
    report_data = data_draft["report"]
    assert "title" in report_data

    # Render report to docx
    resp_render = await client.post(
        "/api/reports/render",
        json={
            "type": "vulnerability",
            "data": report_data,
        },
    )
    assert resp_render.status_code == 200
    assert (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        in resp_render.headers.get("content-type", "")
    )
    assert len(resp_render.content) > 1000


@pytest.mark.asyncio
async def test_scrape_endpoint_reports_reader_fallback_provenance(client: AsgiClient) -> None:
    article = ScrapedArticle(
        url="https://www.cloudsek.com/blog/example",
        title="Bài lấy qua nguồn dự phòng",
        raw_text="Nội dung Markdown đủ dài để dùng cho báo cáo kỹ thuật.",
        paragraphs=["Nội dung Markdown đủ dài để dùng cho báo cáo kỹ thuật."],
        fetched_via="reader",
    )
    with patch("api.routes.reports.scrape_article", return_value=article):
        response = await client.post(
            "/api/reports/scrape",
            json={"url": "https://www.cloudsek.com/blog/example"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["fetched_via"] == "reader"
    assert payload["raw_text"] == article.raw_text


@pytest.mark.asyncio
async def test_scrape_endpoint_rejects_successful_empty_extraction(client: AsgiClient) -> None:
    empty_article = ScrapedArticle(
        url="https://example.com/empty",
        title="Empty",
        raw_text="",
        error="Không trích xuất được nội dung bài viết từ URL",
    )
    with patch("api.routes.reports.scrape_article", return_value=empty_article):
        response = await client.post(
            "/api/reports/scrape",
            json={"url": "https://example.com/empty"},
        )

    assert response.status_code == 422
    assert "Không trích xuất" in response.json()["error"]


@pytest.mark.asyncio
async def test_draft_endpoint_scrapes_url_when_text_is_absent(client: AsgiClient) -> None:
    source = ScrapedArticle(
        url="https://example.com/advisory",
        title="Fetched advisory",
        raw_text="Markdown article content with technical details.",
        paragraphs=["Markdown article content with technical details."],
    )

    class FakeAdapter:
        async def draft_vulnerability(
            self, article, *, severity, qualifier_sentence, date_str, report_prefix
        ):
            assert article.raw_text == source.raw_text
            assert qualifier_sentence == ""
            return VulnerabilityReportData(
                title="Drafted advisory",
                severity=severity,
                summary="Summary",
                qualifier_sentence=qualifier_sentence,
            )

        async def draft_malware(self, article, *, severity, date_str, report_prefix):
            raise AssertionError("malware adapter should not be called")

    with (
        patch("api.routes.reports.scrape_article", return_value=source),
        patch("api.routes.reports.get_available_drafting_adapter", return_value=FakeAdapter()),
    ):
        response = await client.post(
            "/api/reports/draft",
            json={"type": "vulnerability", "url": source.url},
        )

    assert response.status_code == 200
    assert response.json()["report"]["title"] == "Drafted advisory"
    report = response.json()["report"]
    assert re.fullmatch(r"MTI_\d{8}01", report["report_id"])
    assert re.fullmatch(r"ngày \d{2} tháng \d{2} năm \d{4}", report["date_str"])
    assert report["qualifier_sentence"] == ""


@pytest.mark.asyncio
async def test_draft_endpoint_keeps_every_supplied_source_url(client: AsgiClient) -> None:
    class FakeAdapter:
        async def draft_vulnerability(self, article, *, severity, qualifier_sentence, date_str, report_prefix):
            return VulnerabilityReportData(title="September advisory", severity=severity)

        async def draft_malware(self, article, *, severity, date_str, report_prefix):
            raise AssertionError("malware adapter should not be called")

    source_urls = [
        "https://vendor.example/advisories/CVE-2026-1001",
        "https://vendor.example/advisories/CVE-2026-1002",
    ]
    with patch("api.routes.reports.get_available_drafting_adapter", return_value=FakeAdapter()):
        response = await client.post(
            "/api/reports/draft",
            json={
                "type": "vulnerability",
                "text": "NGUỒN 1: CVE-2026-1001\n\nNGUỒN 2: CVE-2026-1002",
                "source_urls": source_urls,
            },
        )

    assert response.status_code == 200
    assert response.json()["report"]["reference_urls"] == source_urls


@pytest.mark.asyncio
async def test_spa_serving(client: AsgiClient) -> None:
    # Root returns index.html
    resp_root = await client.get("/")
    assert resp_root.status_code == 200
    assert "MBI Admin Console" in resp_root.text or "root" in resp_root.text

    # Any client side route (e.g. /incidents) returns the SPA shell
    resp_spa = await client.get("/operations")
    assert resp_spa.status_code == 200
    assert "MBI Admin Console" in resp_spa.text or "root" in resp_spa.text


@pytest.mark.asyncio
async def test_list_incidents_endpoint(
    client: AsgiClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3

    db_path = tmp_path / "sni" / "mti-state.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE incidents(incident_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, identity_json TEXT NOT NULL, current_facts_json TEXT NOT NULL);
        CREATE TABLE observations(message_id INTEGER PRIMARY KEY, incident_id TEXT, features_json TEXT NOT NULL, decision TEXT NOT NULL, audit_json TEXT NOT NULL);
        CREATE TABLE incident_revisions(revision_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL, observed_at TEXT NOT NULL, material_facts_json TEXT NOT NULL, source_message_id INTEGER NOT NULL);
        CREATE TABLE incident_sources(incident_id TEXT NOT NULL, message_id INTEGER NOT NULL, canonical_url TEXT, source_role TEXT NOT NULL, PRIMARY KEY(incident_id, message_id));
        CREATE TABLE rule_policy_snapshots(policy_hash TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
        CREATE TABLE observation_rule_decisions(message_id INTEGER NOT NULL, rule_id TEXT NOT NULL, incident_id TEXT, policy_hash TEXT NOT NULL, decision_kind TEXT NOT NULL, reason_codes_json TEXT NOT NULL, PRIMARY KEY(message_id, rule_id));
        """
    )
    conn.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?)",
        ("inc-api-1", "general_note", "2026-09-03T10:00:00Z", "2026-09-03T10:00:00Z", "[]", "[]"),
    )
    obs_payload = {
        "profile_data": {
            "service": "MB Bank App",
            "symptom": "chậm giao dịch",
            "scope": "multiple_users",
            "reporter": "User",
        }
    }
    conn.execute(
        "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
        (1, "inc-api-1", json.dumps(obs_payload), "new_incident", "{}"),
    )
    rule_snapshot = {
        "rules": [
            {"id": "transaction-failure-high", "priority": "high", "description": "Lỗi giao dịch"}
        ]
    }
    conn.execute(
        "INSERT INTO rule_policy_snapshots VALUES (?, ?)",
        ("hash-rule", json.dumps(rule_snapshot)),
    )
    conn.execute(
        "INSERT INTO observation_rule_decisions VALUES (?, ?, ?, ?, ?, ?)",
        (1, "transaction-failure-high", "inc-api-1", "hash-rule", "new_incident", "[]"),
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr("api.routes.incidents._resolve_profile_database", lambda _pid: db_path)

    resp = await client.get("/api/profiles/sni/incidents")
    assert resp.status_code == 200
    data = resp.json()
    assert data["profile_id"] == "sni"
    assert len(data["incidents"]) == 1
    inc = data["incidents"][0]
    assert inc["incident_id"] == "inc-api-1"
    assert inc["severity"] == "HIGH"
    assert inc["legacy_rule_trace_missing"] is False
    assert inc["affected_products"] == ["MB Bank App"]
    assert inc["targets"] == ["chậm giao dịch"]
    assert inc["profile_data"]["service"] == "MB Bank App"


@pytest.mark.asyncio
async def test_incidents_endpoint_uses_cursor_and_time_range(
    client: AsgiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def card(index: int, timestamp: str) -> IncidentCard:
        return IncidentCard(
            incident_id=f"inc-{index:03}",
            matched_rules=(),
            severity="HIGH",
            first_seen_at=timestamp,
            last_seen_at=timestamp,
            observation_count=1,
            revision_count=0,
            threat_actor=None,
            targets=(),
            cves=(),
            affected_products=(),
            evidence_summary=(),
            source_message_id=index,
            source_url=None,
        )

    cards = [card(index, f"2026-09-09T{index:02}:00:00Z") for index in range(13)]
    cards.append(card(99, "2026-09-08T23:00:00Z"))
    monkeypatch.setattr("api.routes.incidents.load_incident_cards", lambda **_kwargs: cards)
    monkeypatch.setattr("api.routes.incidents._resolve_profile_database", lambda _: None)

    first = await client.get(
        "/api/profiles/mti/incidents",
        params={"from": "2026-09-09T00:00:00Z", "to": "2026-09-09T12:00:00Z"},
    )

    assert first.status_code == 200
    first_data = first.json()
    assert first_data["total"] == 13
    assert len(first_data["incidents"]) == 12
    assert first_data["next_cursor"]

    second = await client.get(
        "/api/profiles/mti/incidents",
        params={
            "from": "2026-09-09T00:00:00Z",
            "to": "2026-09-09T12:00:00Z",
            "cursor": first_data["next_cursor"],
        },
    )

    assert second.status_code == 200
    assert second.json()["total"] == 13
    assert [item["incident_id"] for item in second.json()["incidents"]] == ["inc-000"]


@pytest.mark.asyncio
async def test_incidents_endpoint_sorts_by_latest_when_requested(client: AsgiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("api.routes.incidents._resolve_profile_database", lambda _: None)
    def card(incident_id: str, severity: str, timestamp: str) -> IncidentCard:
        return IncidentCard(
            incident_id=incident_id, matched_rules=(), severity=severity,
            first_seen_at=timestamp, last_seen_at=timestamp, observation_count=1,
            revision_count=0, threat_actor=None, targets=(), cves=(), affected_products=(),
            evidence_summary=(), source_message_id=1, source_url=None,
        )

    monkeypatch.setattr("api.routes.incidents.load_incident_cards", lambda **_kwargs: [
        card("critical-old", "CRITICAL", "2026-09-08T09:00:00Z"),
        card("low-new", "LOW", "2026-09-09T09:00:00Z"),
    ])

    response = await client.get("/api/profiles/mti/incidents", params={"sort": "latest"})

    assert response.status_code == 200
    assert [item["incident_id"] for item in response.json()["incidents"]] == ["low-new", "critical-old"]


@pytest.mark.asyncio
async def test_sni_rule_metadata_exposes_only_sni_fields(client: AsgiClient) -> None:
    resp = await client.get("/api/profiles/sni/rules")
    assert resp.status_code == 200
    body = resp.json()
    assert {field["key"] for field in body["profile_fields"]} >= {"service", "symptom", "scope"}
    assert "cve" not in {field["key"] for field in body["profile_fields"]}


@pytest.mark.asyncio
async def test_api_rule_update_rejects_unknown_identity_key(client: AsgiClient) -> None:
    resp = await client.put(
        "/api/profiles/sni/rules/entry/service-outage-critical",
        json={"dedup": {"enabled": True, "ttl_hours": 4, "identity_fields": ["not_a_valid_field"]}},
    )
    assert resp.status_code == 400
    assert "identity field" in resp.json().get("error", "")


@pytest.mark.asyncio
async def test_api_rule_update_mti_material_fact_fields(client: AsgiClient) -> None:
    resp = await client.put(
        "/api/profiles/mti/rules/entry/vendor-bulletin",
        json={
            "description": "Bản tin bảo mật tổng hợp chính thức, bản vá định kỳ hàng tháng từ nhà cung cấp (Patch Tuesday, SAP Security Patch Day, Oracle CPU, Chrome monthly update) hoặc đợt phát hành bảo mật gộp nhiều lỗ hổng theo phiên bản (vd WordPress 7.1.5 vá 18 lỗ hổng, Ruby 4.0.10 vá 7 lỗ hổng, PHP 8.5.13 vá 18 lỗ hổng) khi bài viết nêu rõ mã advisory tường minh (`APSB`, `FG-IR`, `PAN-SA`, `cisco-sa`, `VMSA`, `CPU`) + tên hãng, HOẶC nêu rõ `release_cycle` (`<vendor>:<cycle>:YYYY-MM` hoặc `<product>:<version>`). Không gán cho tin chỉ nêu một lỗ hổng/CVE đơn lẻ.",
            "dedup": {
                "enabled": True,
                "ttl_hours": "unlimited",
                "secondary_ttl_hours": 168,
                "identity_fields": ["advisory_id", "vendor", "release_cycle"],
                "identity_key_groups": [["advisory_id", "vendor"], ["release_cycle"]],
                "material_fact_types": ["cve", "affected_product", "exploitation"],
                "authoritative_sources": [
                    "microsoft.com", "google.com", "apple.com", "cisco.com",
                    "fortinet.com", "paloaltonetworks.com", "sap.com", "oracle.com",
                    "adobe.com", "broadcom.com", "vmware.com", "cisa.gov",
                ],
            },
            "criteria": {
                "custom_terms": [
                    "Patch Tuesday",
                    "Security Update Guide",
                    "security advisory",
                    "security bulletin",
                    "Critical Patch Update",
                    "security update",
                    "security release",
                ],
                "requires_explicit_source_evidence": True,
            },
        },
    )
    assert resp.status_code == 200, resp.json()
    data = resp.json()
    assert data.get("profile_id") == "mti"


def test_job_store_list_jobs_clamps_limit(tmp_path: Path) -> None:
    from api.job_store import JobStore

    store = JobStore(db_path=tmp_path / "jobs.sqlite")
    for i in range(105):
        store.create_job(f"p-{i % 2}", f"op-{i}", f"Op {i}")
    jobs = store.list_jobs(limit=100000)
    assert len(jobs) <= 100


def test_job_store_list_jobs_clamps_negative_and_zero(tmp_path: Path) -> None:
    from api.job_store import JobStore

    store = JobStore(db_path=tmp_path / "jobs.sqlite")
    store.create_job("p1", "op", "Op")
    assert len(store.list_jobs(limit=0)) >= 1
    assert len(store.list_jobs(limit=-5)) >= 1


def test_job_store_marks_orphaned_running_job_interrupted_on_restart(tmp_path: Path) -> None:
    from api.job_store import JobStore

    database = tmp_path / "jobs.sqlite"
    first = JobStore(db_path=database)
    job = first.create_job("mti", "run", "Start batch run")
    first.update_job_status(job.id, "running")

    restored = JobStore(db_path=database).get_job(job.id)

    assert restored is not None
    assert restored.status == "interrupted"
    assert restored.completed_at is not None


def test_job_store_keeps_external_cli_running_jobs_on_admin_restart(tmp_path: Path) -> None:
    from api.job_store import JobStore

    database = tmp_path / "jobs.sqlite"
    first = JobStore(db_path=database)
    job = first.create_job(
        "mti",
        "realtime",
        "realtime",
        metadata={"runner": "external-cli", "trigger": "realtime"},
    )
    first.update_job_status(job.id, "running")

    restored = JobStore(db_path=database).get_job(job.id)

    assert restored is not None
    assert restored.status == "running"


def test_execute_operation_suppresses_nested_cli_job_history() -> None:
    import api.executor as executor

    captured: dict[str, str] = {}

    def fake_cli_main(_argv: list[str], deps: object) -> int:
        captured.update(getattr(deps, "environ"))
        return 0

    with patch.object(executor, "cli_main", side_effect=fake_cli_main):
        exit_code, _log_output = executor.execute_operation("status", profile_id="mti")

    assert exit_code == 0
    assert captured["MBI_JOB_HISTORY_SUPPRESS"] == "1"


@pytest.mark.asyncio
async def test_job_runner_truncates_huge_log_output(tmp_path: Path) -> None:
    from api.job_store import JobRunner, JobStore

    store = JobStore(db_path=tmp_path / "jobs.sqlite")
    runner = JobRunner(store=store)
    huge = "x" * 25000

    class BigResult:
        succeeded = True

        def __str__(self) -> str:
            return huge

    job = store.create_job("p1", "op", "Op")
    await runner._run_job(job.id, lambda: BigResult())
    stored = store.get_job(job.id)
    assert stored is not None
    assert len(stored.log_output) <= 20000


@pytest.mark.asyncio
async def test_job_runner_marks_dict_failure_with_its_cli_exit_code(tmp_path: Path) -> None:
    from api.job_store import JobRunner, JobStore

    store = JobStore(db_path=tmp_path / "jobs.sqlite")
    runner = JobRunner(store=store)
    job = store.create_job("mti", "run", "Start batch run")

    await runner._run_job(
        job.id, lambda: {"succeeded": False, "exit_code": 40, "output": "timeout"}
    )

    stored = store.get_job(job.id)
    assert stored is not None
    assert stored.status == "failed"
    assert stored.exit_code == 40
    assert stored.log_output == "timeout"


@pytest.mark.asyncio
async def test_job_runner_truncates_error_log_output(tmp_path: Path) -> None:
    from api.job_store import JobRunner, JobStore

    store = JobStore(db_path=tmp_path / "jobs.sqlite")
    runner = JobRunner(store=store)

    def boom() -> None:
        raise RuntimeError("y" * 25000)

    job = store.create_job("p1", "op", "Op")
    await runner._run_job(job.id, boom)
    stored = store.get_job(job.id)
    assert stored is not None
    assert len(stored.log_output) <= 20000


@pytest.mark.asyncio
async def test_operations_jobs_route_clamps_limit(client: AsgiClient) -> None:
    import api.routes.operations as ops_routes

    captured: dict[str, object] = {}
    real_list_jobs = ops_routes.get_job_store().list_jobs

    def spy_list_jobs(limit: int = 50, profile_id: str | None = None):  # type: ignore[no-untyped-def]
        captured["limit"] = limit
        return real_list_jobs(limit=limit, profile_id=profile_id)

    with patch.object(ops_routes, "get_job_store") as mock_store_factory:
        mock_store_factory.return_value.list_jobs = spy_list_jobs  # type: ignore[attr-defined]
        response = await client.get("/api/operations/jobs", params={"limit": "100000"})
    assert response.status_code == 200
    assert int(captured.get("limit", 100000)) <= 100


def test_execute_operation_timeout(tmp_path: Path) -> None:
    import subprocess as sp

    import api.executor as executor

    def fake_run(*args: object, **kwargs: object) -> object:
        assert kwargs.get("timeout") == 600
        raise sp.TimeoutExpired(cmd="x", timeout=600)

    with patch.object(executor.subprocess, "run", side_effect=fake_run):
        exit_code, log_output = executor.execute_operation(
            "quality", profile_id="mti", confirmed=False
        )
    assert exit_code == 1
    assert log_output == "Execution timed out after 600s"


@pytest.mark.asyncio
async def test_incident_api_merge_and_split_validation(client: AsgiClient) -> None:
    # Validation failure: missing merge_ids
    res = await client.post("/api/profiles/mti/incidents/merge", json={"canonical_id": "inc-1"})
    assert res.status_code == 400
    assert "required" in res.json().get("error", "")

    # Validation failure: missing observation_ids
    res = await client.post("/api/profiles/mti/incidents/split", json={"incident_id": "inc-1"})
    assert res.status_code == 400
    assert "required" in res.json().get("error", "")

    # Not found on nonexistent incident detail
    res = await client.get("/api/profiles/mti/incidents/nonexistent-inc-12345")
    assert res.status_code == 404

@pytest.mark.asyncio
async def test_incident_api_promote_validation(client: AsgiClient) -> None:
    # Missing message_id
    res = await client.post("/api/profiles/mti/incidents/promote", json={})
    assert res.status_code == 400
    assert "message_id" in res.json().get("error", "")

    # Nonexistent message_id
    res2 = await client.post("/api/profiles/mti/incidents/promote", json={"message_id": 999999999})
    assert res2.status_code in {400, 500}

