"""Tests for mbi_plugin_sdk: manifest, auth, idempotency, outputs, async callback."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from starlette.testclient import TestClient

from mbi_plugin_sdk import ActionContext, Field, MBIPlugin, PluginResult, RowAction


def _build_test_plugin(tmp_path: Path) -> tuple[MBIPlugin, dict[str, int]]:
    counters = {"sync": 0, "async": 0}
    plugin = MBIPlugin(
        plugin_id="demo-partner",
        name="Demo Partner Plugin",
        version="1.2.0",
        description="SDK test plugin",
        creds_file=tmp_path / "creds.json",
        auto_register=False,
        config_schema=[
            Field("endpoint", label="Endpoint", default="https://example.local"),
            Field("api_token", label="Token", secret=True),
        ],
    )
    plugin.set_credentials(mbi_api_key="mbi_key_test", invoke_secret="inv_secret_test")

    @plugin.action(
        "list_items",
        label="List Items",
        output_type="table",
        input_schema=[Field("q", label="Query", default="")],
        row_action=RowAction("detail", label="Detail", param_map={"id": "id"}),
    )
    def list_items(ctx: ActionContext) -> PluginResult:
        counters["sync"] += 1
        return PluginResult.table(
            columns=["id", "title"],
            rows=[{"id": "1", "title": f"Match {ctx.inputs.get('q', '')}"}],
            summary="1 row",
        )

    @plugin.action("detail", label="Detail", output_type="markdown")
    async def detail(ctx: ActionContext) -> PluginResult:
        return PluginResult.markdown(f"# Item {ctx.inputs.get('id')}", summary="Detail ok")

    @plugin.action("export", label="Export", output_type="file")
    def export_file(ctx: ActionContext) -> PluginResult:
        return PluginResult.file("report.txt", b"hello-mbi", summary="Exported")

    @plugin.action("fail_me", label="Fail")
    def fail_me(ctx: ActionContext) -> PluginResult:
        raise RuntimeError("boom")

    @plugin.action("async_job", label="Async Job", mode="async", output_type="markdown")
    async def async_job(ctx: ActionContext) -> PluginResult:
        counters["async"] += 1
        return PluginResult.markdown(f"Async done for {ctx.profile_id}", summary="Async ok")

    return plugin, counters


def test_sdk_manifest_health_auth_and_idempotency(tmp_path: Path):
    plugin, counters = _build_test_plugin(tmp_path)
    app = plugin.as_asgi()

    with TestClient(app) as client:
        # Health & manifest are public
        h = client.get("/mbi/health")
        assert h.status_code == 200
        assert h.json()["claimed"] is True

        m = client.get("/mbi/manifest").json()
        assert m["plugin_id"] == "demo-partner"
        assert m["config_schema"][1]["secret"] is True
        assert m["actions"][0]["row_action"]["action_id"] == "detail"

        # Missing or wrong Bearer token -> 401
        assert client.post("/mbi/actions/list_items/invoke", json={"inputs": {}}).status_code == 401
        assert client.post(
            "/mbi/actions/list_items/invoke",
            headers={"Authorization": "Bearer wrong"},
            json={"inputs": {}},
        ).status_code == 401

        auth_headers = {"Authorization": "Bearer inv_secret_test", "Idempotency-Key": "run-123"}
        r1 = client.post(
            "/mbi/actions/list_items/invoke",
            headers=auth_headers,
            json={"run_id": "run-123", "inputs": {"q": "cve"}},
        )
        assert r1.status_code == 200
        assert r1.json()["output_type"] == "table"
        assert r1.json()["output"]["rows"][0]["title"] == "Match cve"
        assert counters["sync"] == 1

        # Replay same Idempotency-Key -> handler NOT called twice
        r2 = client.post(
            "/mbi/actions/list_items/invoke",
            headers=auth_headers,
            json={"run_id": "run-123", "inputs": {"q": "cve"}},
        )
        assert r2.status_code == 200
        assert r2.headers.get("X-Idempotency-Replayed") == "true"
        assert counters["sync"] == 1

        # Markdown, file, and unhandled exception -> structured failed envelope
        md = client.post(
            "/mbi/actions/detail/invoke",
            headers={"Authorization": "Bearer inv_secret_test"},
            json={"inputs": {"id": "42"}},
        )
        assert md.status_code == 200
        assert md.json()["output"] == "# Item 42"

        fl = client.post(
            "/mbi/actions/export/invoke",
            headers={"Authorization": "Bearer inv_secret_test"},
            json={"inputs": {}},
        )
        assert fl.status_code == 200
        assert fl.json()["artifact_filename"] == "report.txt"
        assert fl.json()["artifact_content_b64"]

        err = client.post(
            "/mbi/actions/fail_me/invoke",
            headers={"Authorization": "Bearer inv_secret_test"},
            json={"inputs": {}},
        )
        assert err.status_code == 200
        assert err.json()["status"] == "failed"
        assert "boom" in err.json()["error"]


def test_sdk_async_action_dispatches_callback(tmp_path: Path, monkeypatch):
    plugin, counters = _build_test_plugin(tmp_path)
    delivered: list[tuple[str, dict[str, Any]]] = []

    async def fake_send_callback(callback_url: str, result: PluginResult) -> None:
        delivered.append((callback_url, result.to_payload()))

    monkeypatch.setattr(plugin, "_send_callback", fake_send_callback)

    with TestClient(plugin.as_asgi()) as client:
        resp = client.post(
            "/mbi/actions/async_job/invoke",
            headers={
                "Authorization": "Bearer inv_secret_test",
                "Idempotency-Key": "run-async-1",
                "X-MBI-Run-Id": "run-async-1",
                "X-MBI-Callback-Url": "http://127.0.0.1:8501/api/plugins/runs/run-async-1/callback",
            },
            json={"run_id": "run-async-1", "profile_id": "mti", "inputs": {}},
        )
        assert resp.status_code == 202
        assert resp.json()["status"] == "accepted"

    assert counters["async"] == 1
    assert len(delivered) == 1
    assert delivered[0][0].endswith("/api/plugins/runs/run-async-1/callback")
    assert delivered[0][1]["status"] == "succeeded"
    assert delivered[0][1]["output"] == "Async done for mti"


def test_sdk_advertises_explicit_local_runtime_in_manifest_and_register(tmp_path: Path):
    script_file = tmp_path / "my_plugin.py"
    script_file.write_text("print('hi')\n", encoding="utf-8")

    plugin = MBIPlugin(
        plugin_id="local-sdk-test",
        name="Local SDK Test",
        base_url="http://127.0.0.1:9199",
        local_path=script_file,
        local_command=["python3", str(script_file)],
        creds_file=tmp_path / "creds.json",
        auto_register=False,
    )
    m = plugin.manifest()
    assert m["local_runtime"]["local_path"] == str(script_file.resolve())
    assert "my_plugin.py" in m["local_runtime"]["local_command"]

    captured: dict[str, Any] = {}

    class _FakeResp:
        status = 202

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self):
            return {"status": "pending", "plugin_id": "local-sdk-test"}

    class _FakeSession:
        def post(self, url, *, json, headers):
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            return _FakeResp()

    res = asyncio.run(plugin.register(session=_FakeSession()))  # type: ignore[arg-type]
    assert res["http_status"] == 202
    assert captured["json"]["local_path"] == str(script_file.resolve())
    assert "my_plugin.py" in captured["json"]["local_command"]


def test_sdk_renders_installs_and_uninstalls_systemd_service(tmp_path: Path):
    proj_dir = tmp_path / "my-plugin"
    venv_bin = proj_dir / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    venv_py = venv_bin / "python"
    venv_py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    venv_py.chmod(0o755)
    entry = proj_dir / "vti_plugin.py"
    entry.write_text("print('run')\n", encoding="utf-8")
    dotenv = proj_dir / ".env"
    dotenv.write_text("PLUGIN_PORT=9105\n", encoding="utf-8")

    plugin = MBIPlugin(
        plugin_id="vti-test",
        name="VTI Test",
        mbi_url="http://127.0.0.1:8501",
        local_path=entry,
        creds_file=tmp_path / "creds.json",
        auto_register=False,
    )
    assert plugin.service_name == "mbi-plugin-vti-test.service"

    unit = plugin.render_systemd_service()
    assert f"WorkingDirectory={proj_dir.resolve()}" in unit
    assert f"EnvironmentFile=-{dotenv.resolve()}" in unit
    assert f"ExecStart={venv_py.resolve()} {entry.resolve()}" in unit
    assert "Restart=always" in unit
    assert "WantedBy=default.target" in unit

    svc_dir = tmp_path / "systemd-user"
    installed = plugin.install_systemd_service(service_dir=svc_dir)
    unit_file = svc_dir / "mbi-plugin-vti-test.service"
    assert unit_file.is_file()
    assert installed["service_path"] == str(unit_file)
    assert "ExecStart=" in unit_file.read_text(encoding="utf-8")

    removed = plugin.uninstall_systemd_service(service_dir=svc_dir)
    assert removed["removed"] is True
    assert not unit_file.exists()
