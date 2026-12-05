"""Tests for SDK version discovery, bundle download, and plugin auto-update."""

from __future__ import annotations

import asyncio
import base64
import secrets
from pathlib import Path
from typing import Any

from starlette.testclient import TestClient

from api.app import app
from api.auth.store import (
    create_api_key,
    create_user,
    ensure_plugin_service_user,
    get_user_by_username,
    init_auth_db,
)
from api.plugin_sdk_dist import (
    DEFAULT_SDK_DIR,
    build_sdk_manifest,
    read_sdk_version,
)
from api.plugin_store import (
    approve_plugin_registration,
    init_plugin_db,
    list_invite_codes,
    register_plugin_request,
)
from sdk.python import SDK_VERSION, MBIPlugin
from sdk.python.plugin import parse_sdk_version


class _MockResponse:
    def __init__(self, status: int, data: dict[str, Any]) -> None:
        self.status = status
        self._data = data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self):
        return self._data


class _MockSession:
    def __init__(self, routes: dict[str, tuple[int, dict[str, Any]]]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, dict[str, str]]] = []

    def get(self, url: str, *, headers: dict[str, str] | None = None, timeout: Any = None):
        self.calls.append((url, dict(headers or {})))
        for suffix, (code, payload) in self.routes.items():
            if url.endswith(suffix):
                return _MockResponse(code, payload)
        return _MockResponse(404, {"error": "not found"})


def _auth(key: str) -> dict[str, str]:
    return {"X-API-Key": key}


def test_sdk_endpoints_rbac_and_bundle_integrity(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("MBI_LOCAL_ROOT", str(tmp_path))
    monkeypatch.setenv("MBI_AUTH_ENABLED", "1")
    # No literal password in the tree: a scanner cannot tell a fixture from a
    # real credential, and neither can a reader.
    monkeypatch.setenv("MBI_ADMIN_PASSWORD", secrets.token_urlsafe(16))

    init_auth_db()
    init_plugin_db()
    admin = get_user_by_username("admin")
    assert admin is not None
    op = create_user("op_sdk", "OpPass123!", role="operator")
    viewer = create_user("viewer_sdk", "ViewPass123!", role="viewer")
    admin_key = create_api_key(int(admin["id"]), "admin")
    op_key = create_api_key(int(op["id"]), "op")
    viewer_key = create_api_key(int(viewer["id"]), "viewer")

    invite = next(i["code"] for i in list_invite_codes(role="admin", user_id=int(admin["id"])) if i["status"] == "active")
    _, reg = register_plugin_request(
        plugin_id="sdk-probe",
        base_url="http://127.0.0.1:9188",
        manifest={"protocol_version": "1.0", "plugin_id": "sdk-probe", "name": "SDK Probe", "actions": []},
        invite_code=invite,
    )
    svc = ensure_plugin_service_user("sdk-probe")
    plugin_key = create_api_key(int(svc["id"]), "plugin service key")
    approve_plugin_registration(reg["registration_id"], service_user_id=int(svc["id"]), api_key=plugin_key)

    with TestClient(app) as client:
        assert client.get("/api/plugins/sdk/version").status_code == 401
        assert client.get("/api/plugins/sdk/version", headers=_auth(op_key)).status_code == 403
        assert client.get("/api/plugins/sdk/version", headers=_auth(viewer_key)).status_code == 403
        assert client.get("/api/plugins/sdk/bundle", headers=_auth(op_key)).status_code == 403

        # Plugin role & admin can inspect version and download bundle
        ver_resp = client.get("/api/plugins/sdk/version", headers=_auth(plugin_key))
        assert ver_resp.status_code == 200
        ver_json = ver_resp.json()
        assert ver_json["sdk_version"] == SDK_VERSION == read_sdk_version(DEFAULT_SDK_DIR)
        assert ver_json["files"]
        assert all("content_b64" not in f for f in ver_json["files"])

        bundle_resp = client.get("/api/plugins/sdk/bundle", headers=_auth(plugin_key))
        assert bundle_resp.status_code == 200
        bundle_json = bundle_resp.json()
        assert bundle_json["sha256"] == ver_json["sha256"]
        assert all("content_b64" in f for f in bundle_json["files"])

        assert client.get("/api/plugins/sdk/version", headers=_auth(admin_key)).status_code == 200


def test_parse_sdk_version_ordering():
    assert parse_sdk_version("1.1.0") == parse_sdk_version("1.1")
    assert parse_sdk_version("1.2.0") > parse_sdk_version("1.1.9")
    assert parse_sdk_version("2.0.0") > parse_sdk_version("1.99.0")
    assert parse_sdk_version("1.1.0rc1") == parse_sdk_version("1.1.0")


def test_check_and_update_sdk_downloads_verifies_and_protects(tmp_path: Path):
    target_dir = tmp_path / "vendored_sdk" / "mbi_plugin_sdk"
    target_dir.mkdir(parents=True)
    old_init = target_dir / "__init__.py"
    old_plugin = target_dir / "plugin.py"
    old_init.write_text('__version__ = "1.0.0"\n', encoding="utf-8")
    old_plugin.write_text('SDK_VERSION = "1.0.0"\n', encoding="utf-8")

    plugin = MBIPlugin(
        plugin_id="auto-upd",
        name="Auto Upd",
        mbi_url="http://127.0.0.1:8501",
        creds_file=tmp_path / "creds.json",
        auto_register=False,
    )
    plugin.set_credentials(mbi_api_key="mbi_key_123", invoke_secret="inv_123")

    # 1. Already up to date -> no bundle download
    up_to_date_sess = _MockSession({
        "/api/plugins/sdk/version": (200, {"sdk_version": "1.1.0", "sha256": "abc", "files": []}),
    })
    res_same = asyncio.run(
        plugin.check_and_update_sdk(session=up_to_date_sess, target_dir=target_dir, current_version="1.1.0")  # type: ignore[arg-type]
    )
    assert res_same["updated"] is False
    assert res_same["reason"] == "up_to_date"
    assert len(up_to_date_sess.calls) == 1

    # 2. Tampered bundle -> rejected without touching disk or leaving tmp files
    bad_raw = b'SDK_VERSION = "1.2.0"\n'
    bad_bundle = {
        "sdk_version": "1.2.0",
        "sha256": "0" * 64,
        "files": [
            {
                "name": "plugin.py",
                "sha256": "f" * 64,
                "size": len(bad_raw),
                "content_b64": base64.b64encode(bad_raw).decode("ascii"),
            }
        ],
    }
    bad_sess = _MockSession({
        "/api/plugins/sdk/version": (200, {"sdk_version": "1.2.0", "sha256": "0" * 64, "files": []}),
        "/api/plugins/sdk/bundle": (200, bad_bundle),
    })
    res_bad = asyncio.run(
        plugin.check_and_update_sdk(session=bad_sess, target_dir=target_dir, current_version="1.0.0")  # type: ignore[arg-type]
    )
    assert res_bad["updated"] is False
    assert res_bad["reason"] == "integrity_mismatch"
    assert old_plugin.read_text(encoding="utf-8") == 'SDK_VERSION = "1.0.0"\n'
    assert not list(target_dir.glob("*.tmp"))

    # 3. Path traversal filename -> rejected
    trav_bundle = {
        "sdk_version": "1.2.0",
        "sha256": "0" * 64,
        "files": [
            {
                "name": "../evil.py",
                "sha256": "0" * 64,
                "size": len(bad_raw),
                "content_b64": base64.b64encode(bad_raw).decode("ascii"),
            }
        ],
    }
    trav_sess = _MockSession({
        "/api/plugins/sdk/version": (200, {"sdk_version": "1.2.0", "sha256": "0" * 64, "files": []}),
        "/api/plugins/sdk/bundle": (200, trav_bundle),
    })
    res_trav = asyncio.run(
        plugin.check_and_update_sdk(session=trav_sess, target_dir=target_dir, current_version="1.0.0")  # type: ignore[arg-type]
    )
    assert res_trav["updated"] is False
    assert res_trav["reason"] == "invalid_bundle_entry"

    # 4. Valid newer bundle (built cleanly from staging dir) -> updates files atomically
    src_stage = tmp_path / "upstream_sdk"
    src_stage.mkdir()
    (src_stage / "__init__.py").write_text('from .plugin import SDK_VERSION\n__version__ = "1.2.0"\n', encoding="utf-8")
    (src_stage / "plugin.py").write_text('SDK_VERSION = "1.2.0"\n# new capability\n', encoding="utf-8")
    manifest = build_sdk_manifest(src_stage, include_content=True)

    good_sess = _MockSession({
        "/api/plugins/sdk/version": (200, {"sdk_version": "1.2.0", "sha256": manifest["sha256"], "files": []}),
        "/api/plugins/sdk/bundle": (200, manifest),
    })
    res_ok = asyncio.run(
        plugin.check_and_update_sdk(session=good_sess, target_dir=target_dir, current_version="1.0.0")  # type: ignore[arg-type]
    )
    assert res_ok["updated"] is True
    assert res_ok["new_version"] == "1.2.0"
    assert 'SDK_VERSION = "1.2.0"' in old_plugin.read_text(encoding="utf-8")
    assert '__version__ = "1.2.0"' in old_init.read_text(encoding="utf-8")
    assert not list(target_dir.glob("*.tmp"))

    # 5. Guard inside MBI's own source tree
    mbi_tree_sess = _MockSession({
        "/api/plugins/sdk/version": (200, {"sdk_version": "9.9.9", "sha256": manifest["sha256"], "files": []}),
    })
    res_guard = asyncio.run(
        plugin.check_and_update_sdk(session=mbi_tree_sess, current_version="1.0.0")  # type: ignore[arg-type]
    )
    assert res_guard["updated"] is False
    assert res_guard["reason"] == "mbi_source_tree"


def test_register_and_claim_triggers_sdk_update_on_connect(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    plugin = MBIPlugin(
        plugin_id="claim-upd",
        name="Claim Upd",
        mbi_url="http://127.0.0.1:8501",
        creds_file=tmp_path / "creds.json",
        auto_register=False,
        auto_update_sdk=True,
    )
    plugin.set_credentials(mbi_api_key="mbi_key_123", invoke_secret="inv_123")

    called: list[bool] = []

    async def fake_update(**kwargs):
        called.append(True)
        return {"updated": False, "reason": "up_to_date"}

    monkeypatch.setattr(plugin, "check_and_update_sdk", fake_update)
    ok = asyncio.run(plugin.register_and_claim())
    assert ok is True
    assert called == [True]
