"""End-to-end API, RBAC, and Idempotency tests for External Workflow Plugins."""

from __future__ import annotations

import base64
import secrets
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from api.app import app
from api.auth.store import create_api_key, create_user, init_auth_db
from api.plugin_store import init_plugin_db
from api.routes import plugins as plugins_routes

SAMPLE_MANIFEST: dict[str, Any] = {
    "protocol_version": "1.0",
    "plugin_id": "partner-reader",
    "name": "Partner Portal Reader",
    "version": "1.0.0",
    "description": "Đọc dữ liệu từ nền tảng đối tác",
    "config_schema": [
        {"key": "api_url", "type": "string"},
        {"key": "api_token", "type": "secret", "secret": True},
    ],
    "actions": [
        {
            "id": "list_records",
            "label": "Danh sách bản ghi",
            "mode": "sync",
            "output_type": "table",
        },
        {
            "id": "sync_async",
            "label": "Đồng bộ nền",
            "mode": "async",
            "output_type": "markdown",
        },
        {
            "id": "export_csv",
            "label": "Xuất CSV",
            "mode": "sync",
            "output_type": "file",
        },
    ],
}


@pytest.fixture()
def plugin_env(monkeypatch, tmp_path: Path):
    """Isolate auth.sqlite and plugins.sqlite in tmp_path with MBI_AUTH_ENABLED=1."""
    monkeypatch.setenv("MBI_LOCAL_ROOT", str(tmp_path))
    monkeypatch.setenv("MBI_AUTH_ENABLED", "1")
    # No literal password in the tree: a scanner cannot tell a fixture from a
    # real credential, and neither can a reader.
    monkeypatch.setenv("MBI_ADMIN_PASSWORD", secrets.token_urlsafe(16))
    monkeypatch.delenv("MBI_PLUGIN_REGISTER_TOKEN", raising=False)
    plugins_routes._REGISTER_HITS.clear()

    init_auth_db()
    init_plugin_db()

    # Create admin key, two operators, and one viewer
    from api.auth.store import get_user_by_username

    admin = get_user_by_username("admin")
    assert admin is not None
    op1 = create_user("op_alice", "OpPass123!", role="operator")
    op2 = create_user("op_bob", "OpPass123!", role="operator")
    viewer = create_user("viewer_eve", "ViewPass123!", role="viewer")

    keys = {
        "admin": create_api_key(int(admin["id"]), "admin test key"),
        "op1": create_api_key(int(op1["id"]), "op1 test key"),
        "op2": create_api_key(int(op2["id"]), "op2 test key"),
        "viewer": create_api_key(int(viewer["id"]), "viewer test key"),
    }
    users = {"admin": admin, "op1": op1, "op2": op2, "viewer": viewer}

    with TestClient(app) as client:
        yield client, keys, users


def _auth(key: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    h = {"X-API-Key": key}
    if extra:
        h.update(extra)
    return h


def _first_active_invite(client: TestClient, admin_key: str) -> str:
    invs = client.get("/api/plugins/invites", headers=_auth(admin_key)).json()["invites"]
    return next(i["code"] for i in invs if i["status"] == "active")


def test_public_register_idempotency_and_conflict(plugin_env):
    client, keys, _ = plugin_env
    payload = {
        "plugin_id": "partner-reader",
        "base_url": "http://127.0.0.1:9101",
        "manifest": SAMPLE_MANIFEST,
    }

    # Missing or invalid invite code is rejected with 403
    assert client.post("/api/plugins/register", json=payload).status_code == 403
    assert client.post("/api/plugins/register", json=payload, headers={"X-Plugin-Invite-Code": "MBI-INV-FAKE-0000"}).status_code == 403

    invite = _first_active_invite(client, keys["admin"])

    r1 = client.post(
        "/api/plugins/register",
        json=payload,
        headers={"Idempotency-Key": "reg-key-1", "X-Plugin-Invite-Code": invite},
    )
    assert r1.status_code == 202
    d1 = r1.json()
    assert d1["status"] == "pending"
    assert d1["registration_id"]
    assert d1["claim_secret"]

    # Same Idempotency-Key + same payload -> replayed exact response
    r2 = client.post(
        "/api/plugins/register",
        json=payload,
        headers={"Idempotency-Key": "reg-key-1", "X-Plugin-Invite-Code": invite},
    )
    assert r2.status_code == 202
    assert r2.headers.get("X-Idempotency-Replayed") == "true"
    assert r2.json()["registration_id"] == d1["registration_id"]

    # Same Idempotency-Key + different payload -> 409 Conflict
    r_conflict = client.post(
        "/api/plugins/register",
        json={**payload, "base_url": "http://127.0.0.1:9999"},
        headers={"Idempotency-Key": "reg-key-1", "X-Plugin-Invite-Code": invite},
    )
    assert r_conflict.status_code == 409

    # Different/no Idempotency-Key for same pending plugin_id with its own invite -> deduplicated (202, same registration_id)
    r3 = client.post("/api/plugins/register", json=payload, headers={"X-Plugin-Invite-Code": invite})
    assert r3.status_code == 202
    assert r3.json()["status"] == "pending"
    assert r3.json()["registration_id"] == d1["registration_id"]

    # Another plugin trying to reuse the same invite code -> 403
    r_reuse = client.post(
        "/api/plugins/register",
        json={"plugin_id": "hijack-plugin", "base_url": "http://127.0.0.1:9199", "manifest": SAMPLE_MANIFEST},
        headers={"X-Plugin-Invite-Code": invite},
    )
    assert r_reuse.status_code == 403


def test_only_admin_can_approve_and_one_time_claim(plugin_env):
    client, keys, _ = plugin_env
    invite = _first_active_invite(client, keys["admin"])
    reg = client.post(
        "/api/plugins/register",
        headers={"X-Plugin-Invite-Code": invite},
        json={"plugin_id": "partner-reader", "base_url": "http://127.0.0.1:9101", "manifest": SAMPLE_MANIFEST},
    ).json()
    reg_id = reg["registration_id"]
    claim_secret = reg["claim_secret"]

    # Before approval, claim returns 202 pending
    c_pending = client.post(f"/api/plugins/register/{reg_id}/claim", json={"claim_secret": claim_secret})
    assert c_pending.status_code == 202

    # Operator & Viewer are strictly forbidden from approving, rejecting, or assigning
    for non_admin in ("op1", "viewer"):
        assert client.post(f"/api/plugins/register/{reg_id}/approve", headers=_auth(keys[non_admin])).status_code == 403
        assert client.post(f"/api/plugins/register/{reg_id}/reject", headers=_auth(keys[non_admin])).status_code == 403
        assert client.put(
            "/api/plugins/partner-reader/assignments",
            headers=_auth(keys[non_admin]),
            json={"user_ids": []},
        ).status_code == 403

    # Admin approves with Idempotency-Key
    a1 = client.post(
        f"/api/plugins/register/{reg_id}/approve",
        headers=_auth(keys["admin"], {"Idempotency-Key": "approve-1"}),
    )
    assert a1.status_code == 200
    ad1 = a1.json()
    assert ad1["status"] == "approved"
    assert ad1["credentials"]["username"] == "plugin:partner-reader"
    assert ad1["credentials"]["mbi_api_key"]
    assert ad1["credentials"]["invoke_secret"]

    # Idempotent approve replay with same key
    a2 = client.post(
        f"/api/plugins/register/{reg_id}/approve",
        headers=_auth(keys["admin"], {"Idempotency-Key": "approve-1"}),
    )
    assert a2.status_code == 200
    assert a2.headers.get("X-Idempotency-Replayed") == "true"

    # Re-approving without key is also idempotent and does not mint new credentials
    a3 = client.post(f"/api/plugins/register/{reg_id}/approve", headers=_auth(keys["admin"]))
    assert a3.status_code == 200
    assert a3.json()["already_approved"] is True
    assert "credentials" not in a3.json()

    # External service claims credentials ONCE
    c1 = client.post(f"/api/plugins/register/{reg_id}/claim", json={"claim_secret": claim_secret})
    assert c1.status_code == 200
    cd1 = c1.json()
    assert cd1["username"] == "plugin:partner-reader"
    assert cd1["mbi_api_key"] == ad1["credentials"]["mbi_api_key"]
    assert cd1["invoke_secret"] == ad1["credentials"]["invoke_secret"]

    # Second claim -> 410 Gone
    c2 = client.post(f"/api/plugins/register/{reg_id}/claim", json={"claim_secret": claim_secret})
    assert c2.status_code == 410


def test_operator_assignment_isolation_and_run_idempotency(plugin_env, monkeypatch):
    client, keys, users = plugin_env
    invite = _first_active_invite(client, keys["admin"])
    reg = client.post(
        "/api/plugins/register",
        headers={"X-Plugin-Invite-Code": invite},
        json={"plugin_id": "partner-reader", "base_url": "http://127.0.0.1:9101", "manifest": SAMPLE_MANIFEST},
    ).json()
    client.post(f"/api/plugins/register/{reg['registration_id']}/approve", headers=_auth(keys["admin"]))

    calls: list[dict[str, Any]] = []

    async def fake_invoke(*, base_url, action_id, invoke_secret, run_id, callback_url, payload):
        calls.append({"action_id": action_id, "payload": payload, "run_id": run_id})
        return 200, {
            "status": "succeeded",
            "summary": "Loaded 1 row",
            "output_type": "table",
            "output": {"columns": [{"key": "id"}], "rows": [{"id": "PTN-1"}]},
        }

    monkeypatch.setattr(plugins_routes, "_invoke_external_plugin", fake_invoke)

    # Viewer cannot list plugins at all
    assert client.get("/api/plugins", headers=_auth(keys["viewer"])).status_code == 403

    # Neither op1 nor op2 is assigned yet -> list is empty, run is 403
    assert client.get("/api/plugins", headers=_auth(keys["op1"])).json()["plugins"] == []
    assert client.post(
        "/api/plugins/partner-reader/actions/list_records/run",
        headers=_auth(keys["op1"]),
        json={"inputs": {"keyword": "abc"}},
    ).status_code == 403

    # Admin assigns ONLY op1 (rejects viewer id if attempted)
    bad_assign = client.put(
        "/api/plugins/partner-reader/assignments",
        headers=_auth(keys["admin"]),
        json={"user_ids": [int(users["viewer"]["id"])]},
    )
    assert bad_assign.status_code == 400

    ok_assign = client.put(
        "/api/plugins/partner-reader/assignments",
        headers=_auth(keys["admin"]),
        json={"user_ids": [int(users["op1"]["id"])]},
    )
    assert ok_assign.status_code == 200
    assert ok_assign.json()["assigned_user_ids"] == [int(users["op1"]["id"])]

    # op1 sees and runs plugin; op2 still sees empty & gets 403
    op1_list = client.get("/api/plugins", headers=_auth(keys["op1"])).json()["plugins"]
    assert [p["plugin_id"] for p in op1_list] == ["partner-reader"]
    assert client.get("/api/plugins", headers=_auth(keys["op2"])).json()["plugins"] == []
    assert client.post(
        "/api/plugins/partner-reader/actions/list_records/run",
        headers=_auth(keys["op2"]),
        json={"inputs": {}},
    ).status_code == 403

    # op1 runs action with Idempotency-Key -> external service invoked ONCE
    r1 = client.post(
        "/api/plugins/partner-reader/actions/list_records/run",
        headers=_auth(keys["op1"], {"Idempotency-Key": "run-key-abc"}),
        json={"inputs": {"keyword": "edge"}},
    )
    assert r1.status_code == 200
    run_id = r1.json()["run"]["run_id"]
    assert len(calls) == 1
    assert calls[0]["run_id"] == run_id

    # Replay same Idempotency-Key + same inputs -> cached run, external NOT called again
    r2 = client.post(
        "/api/plugins/partner-reader/actions/list_records/run",
        headers=_auth(keys["op1"], {"Idempotency-Key": "run-key-abc"}),
        json={"inputs": {"keyword": "edge"}},
    )
    assert r2.status_code == 200
    assert r2.headers.get("X-Idempotency-Replayed") == "true"
    assert r2.json()["run"]["run_id"] == run_id
    assert len(calls) == 1

    # Same Idempotency-Key + different inputs -> 409 Conflict
    r_conflict = client.post(
        "/api/plugins/partner-reader/actions/list_records/run",
        headers=_auth(keys["op1"], {"Idempotency-Key": "run-key-abc"}),
        json={"inputs": {"keyword": "different"}},
    )
    assert r_conflict.status_code == 409

    # op1 can list runs for assigned plugin; op2 gets 403
    assert client.get("/api/plugins/partner-reader/runs", headers=_auth(keys["op1"])).status_code == 200
    assert client.get("/api/plugins/partner-reader/runs", headers=_auth(keys["op2"])).status_code == 403


def test_async_callback_plugin_role_isolation_and_file_download(plugin_env, monkeypatch):
    client, keys, _ = plugin_env

    # Register & approve two plugins to verify cross-plugin isolation
    inv1 = _first_active_invite(client, keys["admin"])
    reg1 = client.post(
        "/api/plugins/register",
        headers={"X-Plugin-Invite-Code": inv1},
        json={"plugin_id": "partner-reader", "base_url": "http://127.0.0.1:9101", "manifest": SAMPLE_MANIFEST},
    ).json()
    a1 = client.post(f"/api/plugins/register/{reg1['registration_id']}/approve", headers=_auth(keys["admin"])).json()
    p1_key = a1["credentials"]["mbi_api_key"]

    inv2 = _first_active_invite(client, keys["admin"])
    reg2 = client.post(
        "/api/plugins/register",
        headers={"X-Plugin-Invite-Code": inv2},
        json={
            "plugin_id": "other-plugin",
            "base_url": "http://127.0.0.1:9102",
            "manifest": {**SAMPLE_MANIFEST, "plugin_id": "other-plugin", "name": "Other"},
        },
    ).json()
    a2 = client.post(f"/api/plugins/register/{reg2['registration_id']}/approve", headers=_auth(keys["admin"])).json()
    p2_key = a2["credentials"]["mbi_api_key"]

    # role='plugin' account is strictly isolated from core MBI APIs and cannot be escalated via user role API
    assert client.get("/api/auth/me", headers=_auth(p1_key)).json()["user"]["role"] == "plugin"
    assert client.get("/api/auth/users", headers=_auth(p1_key)).status_code == 403
    assert client.get("/api/profiles", headers=_auth(p1_key)).status_code == 403
    p1_uid = int(a1["plugin"]["service_user_id"])
    escalate = client.put(
        f"/api/auth/users/{p1_uid}/role",
        headers=_auth(keys["admin"]),
        json={"role": "admin"},
    )
    assert escalate.status_code == 400
    assert client.get("/api/auth/me", headers=_auth(p1_key)).json()["user"]["role"] == "plugin"

    # Trigger async run on partner-reader
    async def fake_async_invoke(*, base_url, action_id, invoke_secret, run_id, callback_url, payload):
        if action_id == "export_csv":
            return 200, {
                "status": "succeeded",
                "summary": "CSV ready",
                "output_type": "file",
                "output": {
                    "filename": "partner_export.csv",
                    "content_type": "text/csv",
                    "content_base64": base64.b64encode(b"id,title\n1,Alert\n").decode("ascii"),
                },
            }
        return 202, {"status": "accepted"}

    monkeypatch.setattr(plugins_routes, "_invoke_external_plugin", fake_async_invoke)

    run_resp = client.post(
        "/api/plugins/partner-reader/actions/sync_async/run",
        headers=_auth(keys["admin"]),
        json={"inputs": {}},
    )
    assert run_resp.status_code == 202
    run_id = run_resp.json()["run"]["run_id"]

    # Cross-plugin callback using other-plugin's API key -> 403 Forbidden
    cb_wrong = client.post(
        f"/api/plugins/runs/{run_id}/callback",
        headers=_auth(p2_key),
        json={"status": "succeeded", "output_type": "markdown", "output": "# Hijack"},
    )
    assert cb_wrong.status_code == 403

    # Owner plugin callback succeeds
    cb_ok = client.post(
        f"/api/plugins/runs/{run_id}/callback",
        headers=_auth(p1_key),
        json={"status": "succeeded", "summary": "Done", "output_type": "markdown", "output": "## Report OK"},
    )
    assert cb_ok.status_code == 200
    assert cb_ok.json()["already_recorded"] is False
    assert cb_ok.json()["run"]["output_data"] == "## Report OK"

    # Duplicate callback is idempotent (already_recorded=True, preserves first output)
    cb_dup = client.post(
        f"/api/plugins/runs/{run_id}/callback",
        headers=_auth(p1_key),
        json={"status": "succeeded", "output_type": "markdown", "output": "## Overwrite Attempt"},
    )
    assert cb_dup.status_code == 200
    assert cb_dup.json()["already_recorded"] is True
    assert cb_dup.json()["run"]["output_data"] == "## Report OK"

    # File artifact download works
    file_run = client.post(
        "/api/plugins/partner-reader/actions/export_csv/run",
        headers=_auth(keys["admin"]),
        json={"inputs": {}},
    ).json()["run"]
    dl = client.get(f"/api/plugins/runs/{file_run['run_id']}/download", headers=_auth(keys["admin"]))
    assert dl.status_code == 200
    assert dl.content == b"id,title\n1,Alert\n"


def test_plugin_invite_codes_auto_replenish_and_operator_assignment(plugin_env):
    client, keys, users = plugin_env

    # Default: 5 active invite codes created automatically
    invs = client.get("/api/plugins/invites", headers=_auth(keys["admin"])).json()["invites"]
    active_codes = [i["code"] for i in invs if i["status"] == "active"]
    assert len(active_codes) == 5

    # Viewer forbidden; operators see empty until admin assigns codes
    assert client.get("/api/plugins/invites", headers=_auth(keys["viewer"])).status_code == 403
    assert client.get("/api/plugins/invites", headers=_auth(keys["op1"])).json()["invites"] == []
    assert client.post("/api/plugins/invites", headers=_auth(keys["op1"]), json={"count": 5}).status_code == 403

    # Admin assigns code[0] to op1
    c0 = active_codes[0]
    assign_res = client.put(
        f"/api/plugins/invites/{c0}/assign",
        headers=_auth(keys["admin"]),
        json={"user_id": int(users["op1"]["id"])},
    )
    assert assign_res.status_code == 200
    assert assign_res.json()["invite"]["assigned_user_id"] == int(users["op1"]["id"])

    # op1 sees only c0; op2 still sees empty
    assert [i["code"] for i in client.get("/api/plugins/invites", headers=_auth(keys["op1"])).json()["invites"]] == [c0]
    assert client.get("/api/plugins/invites", headers=_auth(keys["op2"])).json()["invites"] == []

    # Plugin registers using c0 -> admin & op1 both see used_by_plugin_id == 'vti-reader'
    r = client.post(
        "/api/plugins/register",
        headers={"X-Plugin-Invite-Code": c0},
        json={"plugin_id": "vti-reader", "base_url": "http://127.0.0.1:9102", "manifest": SAMPLE_MANIFEST},
    )
    assert r.status_code == 202
    op1_invs = client.get("/api/plugins/invites", headers=_auth(keys["op1"])).json()["invites"]
    assert op1_invs[0]["status"] == "used"
    assert op1_invs[0]["used_by_plugin_id"] == "vti-reader"

    # Exhaust remaining 4 active codes via revoke -> system auto-replenishes 5 brand new active codes
    for code in active_codes[1:]:
        rv = client.delete(f"/api/plugins/invites/{code}", headers=_auth(keys["admin"]))
        assert rv.status_code == 200

    after_invs = client.get("/api/plugins/invites", headers=_auth(keys["admin"])).json()["invites"]
    new_active = [i["code"] for i in after_invs if i["status"] == "active"]
    assert len(new_active) == 5
    assert set(new_active).isdisjoint(set(active_codes))

