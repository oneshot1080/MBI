"""End-to-end API, RBAC, Deduplication, and Telegram Approval tests for Plugin Notifications."""

from __future__ import annotations

import base64
import io
import secrets
from pathlib import Path
from typing import Any

import docx
import pytest
from starlette.testclient import TestClient

from api.app import app
from api.auth.store import create_api_key, create_user, get_user_by_username, init_auth_db
from api.plugin_store import get_plugin_artifacts_dir, init_plugin_db
from api.routes import plugins as plugins_routes

VTI_MANIFEST: dict[str, Any] = {
    "protocol_version": "1.0",
    "plugin_id": "vti-report-converter",
    "name": "VTI Report Converter",
    "version": "1.0.0",
    "description": "VTI Plugin",
    "config_schema": [],
    "actions": [
        {
            "id": "export_report",
            "label": "Xuất báo cáo",
            "mode": "sync",
            "output_type": "file",
        },
        {
            "id": "export_async",
            "label": "Xuất nền",
            "mode": "async",
            "output_type": "file",
        },
    ],
}

DRP_MANIFEST: dict[str, Any] = {
    "protocol_version": "1.0",
    "plugin_id": "drp-alerts",
    "name": "DRP Alerts",
    "version": "1.0.0",
    "description": "DRP Plugin",
    "config_schema": [],
    "actions": [],
}


@pytest.fixture()
def notif_env(monkeypatch, tmp_path: Path):
    """Isolate auth + plugin DBs and register two claimed plugins."""
    monkeypatch.setenv("MBI_LOCAL_ROOT", str(tmp_path))
    monkeypatch.setenv("MBI_AUTH_ENABLED", "1")
    # No literal password in the tree: a scanner cannot tell a fixture from a
    # real credential, and neither can a reader.
    monkeypatch.setenv("MBI_ADMIN_PASSWORD", secrets.token_urlsafe(16))
    monkeypatch.delenv("MBI_PLUGIN_REGISTER_TOKEN", raising=False)
    plugins_routes._REGISTER_HITS.clear()
    plugins_routes.reset_notification_rate_limiter()

    init_auth_db()
    init_plugin_db()

    admin = get_user_by_username("admin")
    assert admin is not None
    op1 = create_user("op_alice", "OpPass123!", role="operator")
    op2 = create_user("op_bob", "OpPass123!", role="operator")
    viewer = create_user("viewer_eve", "ViewPass123!", role="viewer")

    keys = {
        "admin": create_api_key(int(admin["id"]), "admin key"),
        "op1": create_api_key(int(op1["id"]), "op1 key"),
        "op2": create_api_key(int(op2["id"]), "op2 key"),
        "viewer": create_api_key(int(viewer["id"]), "viewer key"),
    }
    users = {"admin": admin, "op1": op1, "op2": op2, "viewer": viewer}

    with TestClient(app) as client:
        for pid, manifest in (
            ("vti-report-converter", VTI_MANIFEST),
            ("drp-alerts", DRP_MANIFEST),
        ):
            invs = client.get(
                "/api/plugins/invites",
                headers={"X-API-Key": keys["admin"]},
            ).json()["invites"]
            invite_code = next(i["code"] for i in invs if i["status"] == "active")
            reg = client.post(
                "/api/plugins/register",
                headers={"X-Plugin-Invite-Code": invite_code},
                json={
                    "plugin_id": pid,
                    "base_url": f"http://127.0.0.1:919{len(pid) % 5}",
                    "manifest": manifest,
                },
            ).json()
            appr = client.post(
                f"/api/plugins/register/{reg['registration_id']}/approve",
                headers={"X-API-Key": keys["admin"]},
            ).json()
            keys[pid] = appr["credentials"]["mbi_api_key"]

        yield client, keys, users


def _auth(key: str) -> dict[str, str]:
    return {"X-API-Key": key}


def _make_docx_bytes(text: str = "Báo cáo VTI mẫu") -> bytes:
    buf = io.BytesIO()
    doc = docx.Document()
    doc.add_paragraph(text)
    doc.save(buf)
    return buf.getvalue()


def test_plugin_ingest_dedupe_and_spoofing_protection(notif_env):
    client, keys, _ = notif_env

    # Operator & viewer cannot push to plugin ingest endpoint; admin without plugin_id gets 400
    assert client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["op1"]),
        json={"event_type": "vti.new_report", "title": "Operator cannot push"},
    ).status_code == 403
    assert client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["viewer"]),
        json={"event_type": "vti.new_report", "title": "Viewer cannot push"},
    ).status_code == 403
    assert client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["admin"]),
        json={"event_type": "vti.new_report", "title": "Admin needs plugin_id"},
    ).status_code == 400

    docx_bytes = _make_docx_bytes("CVE-2026-1234 PoC")
    payload = {
        "plugin_id": "drp-alerts",  # Must be ignored in favor of authenticated plugin:vti-report-converter
        "event_type": "vti.new_report",
        "dedupe_key": "VTI_2026_0768",
        "severity": "high",
        "title": "Báo cáo VTI mới: VTI_2026_0768",
        "message": "Cảnh báo CVE-2026-1234",
        "metadata": {"code_report": "VTI_2026_0768", "cves": ["CVE-2026-1234"]},
        "artifact_filename": "VTI_2026_0768_MTI.docx",
        "artifact_content_b64": base64.b64encode(docx_bytes).decode("ascii"),
        "artifact_content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "review_status": "pending",
    }

    r1 = client.post("/api/plugins/notifications", headers=_auth(keys["vti-report-converter"]), json=payload)
    assert r1.status_code == 201
    d1 = r1.json()
    assert d1["created"] is True
    assert d1["status"] == "created"
    notif = d1["notification"]
    assert notif["plugin_id"] == "vti-report-converter"
    assert notif["review_status"] == "pending"
    assert notif["artifact_filename"] == "VTI_2026_0768_MTI.docx"
    assert notif["metadata"]["file_verification"]["engine"] == "magika"
    assert notif["metadata"]["file_verification"]["label"] == "docx"

    # Re-sending with same (plugin_id, dedupe_key) deduplicates instead of creating a duplicate row
    r2 = client.post("/api/plugins/notifications", headers=_auth(keys["vti-report-converter"]), json=payload)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["created"] is False
    assert d2["status"] == "duplicate"
    assert d2["notification"]["notification_id"] == notif["notification_id"]


def test_rbac_scoping_and_per_user_reads(notif_env):
    client, keys, users = notif_env

    # Assign only vti-report-converter to op1; op2 gets nothing
    assert client.put(
        "/api/plugins/vti-report-converter/assignments",
        headers=_auth(keys["admin"]),
        json={"user_ids": [int(users["op1"]["id"])]},
    ).status_code == 200

    client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["vti-report-converter"]),
        json={"event_type": "vti.new_report", "dedupe_key": "VTI-1", "title": "VTI 1", "review_status": "pending"},
    )
    client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["drp-alerts"]),
        json={"event_type": "drp.scan_failed", "dedupe_key": "DRP-1", "severity": "warning", "title": "DRP 1"},
    )

    # Viewer forbidden
    assert client.get("/api/plugins/notifications", headers=_auth(keys["viewer"])).status_code == 403

    # Admin sees both notifications
    admin_res = client.get("/api/plugins/notifications", headers=_auth(keys["admin"])).json()
    assert len(admin_res["notifications"]) == 2
    assert admin_res["unread_count"] == 2
    assert admin_res["pending_review_count"] == 1

    # op1 sees only VTI, op2 sees 0
    op1_res = client.get("/api/plugins/notifications", headers=_auth(keys["op1"])).json()
    assert [n["plugin_id"] for n in op1_res["notifications"]] == ["vti-report-converter"]
    assert op1_res["unread_count"] == 1

    op2_res = client.get("/api/plugins/notifications", headers=_auth(keys["op2"])).json()
    assert op2_res["notifications"] == []
    assert op2_res["unread_count"] == 0

    # op1 marks VTI notification read -> only op1's unread count drops; admin still sees unread
    vti_id = op1_res["notifications"][0]["notification_id"]
    assert client.post(f"/api/plugins/notifications/{vti_id}/read", headers=_auth(keys["op1"])).status_code == 200
    assert client.get("/api/plugins/notifications", headers=_auth(keys["op1"])).json()["unread_count"] == 0
    assert client.get("/api/plugins/notifications", headers=_auth(keys["admin"])).json()["unread_count"] == 2

    # op1 cannot read unassigned DRP notification
    drp_id = next(n["notification_id"] for n in admin_res["notifications"] if n["plugin_id"] == "drp-alerts")
    assert client.post(f"/api/plugins/notifications/{drp_id}/read", headers=_auth(keys["op1"])).status_code == 403

    # Admin read-all clears admin unread count
    assert client.post("/api/plugins/notifications/read-all", headers=_auth(keys["admin"])).status_code == 200
    assert client.get("/api/plugins/notifications", headers=_auth(keys["admin"])).json()["unread_count"] == 0


def test_telegram_approval_download_and_reject(notif_env, monkeypatch):
    client, keys, users = notif_env
    client.put(
        "/api/plugins/vti-report-converter/assignments",
        headers=_auth(keys["admin"]),
        json={"user_ids": [int(users["op1"]["id"])]},
    )

    docx_bytes = _make_docx_bytes("VTI_2026_0900 real report")
    created = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["vti-report-converter"]),
        json={
            "event_type": "vti.new_report",
            "dedupe_key": "VTI_2026_0900",
            "severity": "critical",
            "title": "Báo cáo VTI mới: VTI_2026_0900",
            "message": "Original summary",
            "artifact_filename": "VTI_2026_0900_MTI.docx",
            "artifact_content_b64": base64.b64encode(docx_bytes).decode("ascii"),
            "artifact_content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "review_status": "pending",
        },
    ).json()["notification"]
    nid = created["notification_id"]

    # Assigned operator & admin can download artifact; unassigned op2 cannot
    dl_op1 = client.get(f"/api/plugins/notifications/{nid}/download", headers=_auth(keys["op1"]))
    assert dl_op1.status_code == 200
    assert dl_op1.content == docx_bytes
    assert client.get(f"/api/plugins/notifications/{nid}/download", headers=_auth(keys["op2"])).status_code == 403

    # Operator cannot approve or reject Telegram delivery
    assert client.post(
        f"/api/plugins/notifications/{nid}/approve-telegram",
        headers=_auth(keys["op1"]),
        json={"caption": "hijack"},
    ).status_code == 403
    assert client.post(
        f"/api/plugins/notifications/{nid}/reject",
        headers=_auth(keys["op1"]),
        json={"note": "nope"},
    ).status_code == 403

    sent_calls: list[dict[str, Any]] = []

    async def fake_send(*, filename: str, content: bytes, caption: str) -> int:
        sent_calls.append({
            "filename": filename,
            "bytes": content,
            "caption": caption,
        })
        return 4242

    monkeypatch.setattr(plugins_routes, "_send_notification_document_to_telegram", fake_send)

    # Admin approves and sends with edited caption
    app_resp = client.post(
        f"/api/plugins/notifications/{nid}/approve-telegram",
        headers=_auth(keys["admin"]),
        json={"caption": "Caption đã duyệt gửi kênh MTI"},
    )
    assert app_resp.status_code == 200
    app_data = app_resp.json()
    assert app_data["telegram_message_id"] == 4242
    assert app_data["notification"]["review_status"] == "approved"
    assert app_data["notification"]["telegram_message_id"] == 4242
    assert sent_calls == [
        {
            "filename": "VTI_2026_0900_MTI.docx",
            "bytes": docx_bytes,
            "caption": "Caption đã duyệt gửi kênh MTI",
        }
    ]

    # Second approve on already-approved notification returns 409 Conflict
    dup_resp = client.post(
        f"/api/plugins/notifications/{nid}/approve-telegram",
        headers=_auth(keys["admin"]),
        json={"caption": "repeat"},
    )
    assert dup_resp.status_code == 409

    # Reject flow on another pending notification
    n2 = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["vti-report-converter"]),
        json={
            "event_type": "vti.new_report",
            "dedupe_key": "VTI_2026_0901",
            "title": "VTI 901",
            "review_status": "pending",
        },
    ).json()["notification"]
    rej_resp = client.post(
        f"/api/plugins/notifications/{n2['notification_id']}/reject",
        headers=_auth(keys["admin"]),
        json={"note": "Không cần gửi Telegram"},
    )
    assert rej_resp.status_code == 200
    assert rej_resp.json()["notification"]["review_status"] == "rejected"


def test_magika_blocks_spoofed_notifications_actions_callbacks_and_telegram(notif_env, monkeypatch):
    client, keys, _ = notif_env

    # 1. Notification ingest with HTML spoofed as .docx is rejected (400) and not stored
    spoof_html = b"<!DOCTYPE html><html><body><script>alert(1)</script></body></html>"
    bad_notif = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["vti-report-converter"]),
        json={
            "event_type": "vti.new_report",
            "dedupe_key": "VTI_SPOOF_1",
            "title": "Spoofed report",
            "artifact_filename": "evil.docx",
            "artifact_content_b64": base64.b64encode(spoof_html).decode("ascii"),
            "review_status": "pending",
        },
    )
    assert bad_notif.status_code == 400
    assert bad_notif.json()["code"] == "file_spoofing_blocked"
    assert client.get("/api/plugins/notifications", headers=_auth(keys["admin"])).json()["notifications"] == []

    # 2. Pre-Telegram re-verification catches on-disk tampering before Telegram send
    good_docx = _make_docx_bytes("Safe content before tamper")
    created = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["vti-report-converter"]),
        json={
            "event_type": "vti.new_report",
            "dedupe_key": "VTI_TAMPER_1",
            "title": "Tamper test",
            "artifact_filename": "safe.docx",
            "artifact_content_b64": base64.b64encode(good_docx).decode("ascii"),
            "review_status": "pending",
        },
    ).json()["notification"]
    nid = created["notification_id"]
    artifact_bin = get_plugin_artifacts_dir() / f"{nid}.bin"
    assert artifact_bin.is_file()
    artifact_bin.write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 120)

    called = False

    async def should_not_send(**kwargs):
        nonlocal called
        called = True
        return 999

    monkeypatch.setattr(plugins_routes, "_send_notification_document_to_telegram", should_not_send)
    tampered_tg = client.post(
        f"/api/plugins/notifications/{nid}/approve-telegram",
        headers=_auth(keys["admin"]),
        json={"caption": "try send"},
    )
    assert tampered_tg.status_code == 400
    assert tampered_tg.json()["code"] == "file_spoofing_blocked"
    assert called is False

    # 3. Sync run action returning ELF binary named report.docx is blocked and marks run failed
    async def fake_invoke(*, base_url, action_id, invoke_secret, run_id, callback_url, payload):
        if action_id == "export_report":
            return 200, {
                "status": "succeeded",
                "output_type": "file",
                "output": {
                    "filename": "fake_sync.docx",
                    "content_base64": base64.b64encode(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 120).decode("ascii"),
                },
            }
        return 202, {"status": "accepted"}

    monkeypatch.setattr(plugins_routes, "_invoke_external_plugin", fake_invoke)

    sync_res = client.post(
        "/api/plugins/vti-report-converter/actions/export_report/run",
        headers=_auth(keys["admin"]),
        json={"inputs": {}},
    )
    assert sync_res.status_code == 400
    assert sync_res.json()["code"] == "file_spoofing_blocked"
    assert sync_res.json()["run"]["status"] == "failed"

    # 4. Async run callback delivering bash script named export.csv is blocked and marks run failed
    async_start = client.post(
        "/api/plugins/vti-report-converter/actions/export_async/run",
        headers=_auth(keys["admin"]),
        json={"inputs": {}},
    )
    assert async_start.status_code == 202
    async_run_id = async_start.json()["run"]["run_id"]

    bad_cb = client.post(
        f"/api/plugins/runs/{async_run_id}/callback",
        headers=_auth(keys["vti-report-converter"]),
        json={
            "status": "succeeded",
            "output_type": "file",
            "output": {
                "filename": "export.csv",
                "content_base64": base64.b64encode(b"#!/bin/bash\nrm -rf /\n").decode("ascii"),
            },
        },
    )
    assert bad_cb.status_code == 400
    assert bad_cb.json()["code"] == "file_spoofing_blocked"
    assert bad_cb.json()["run"]["status"] == "failed"


def test_limits_minute_and_daily_rate_limiting(notif_env):
    client, keys, _ = notif_env

    # Minute rate limit backed by `limits` MovingWindowRateLimiter
    assert (
        client.put(
            "/api/plugins/vti-report-converter",
            headers=_auth(keys["admin"]),
            json={"notify_policy": {"max_per_minute": 2, "max_per_day": 100}},
        ).status_code
        == 200
    )

    for idx in (1, 2):
        res = client.post(
            "/api/plugins/notifications",
            headers=_auth(keys["vti-report-converter"]),
            json={"event_type": "vti.info", "dedupe_key": f"M-{idx}", "title": f"Msg {idx}"},
        )
        assert res.status_code == 201
        assert res.headers.get("x-ratelimit-limit") == "2"

    limited = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["vti-report-converter"]),
        json={"event_type": "vti.info", "dedupe_key": "M-3", "title": "Msg 3"},
    )
    assert limited.status_code == 429
    assert limited.json()["code"] == "notification_rate_limited"
    assert limited.json()["window"] == "minute"
    assert int(limited.headers["retry-after"]) >= 1
    assert limited.headers.get("x-ratelimit-remaining") == "0"

    # Daily durable limit backed by SQLite (reset minute limiter & raise minute cap)
    plugins_routes.reset_notification_rate_limiter()
    assert (
        client.put(
            "/api/plugins/drp-alerts",
            headers=_auth(keys["admin"]),
            json={"notify_policy": {"max_per_minute": 50, "max_per_day": 2}},
        ).status_code
        == 200
    )

    for idx in (1, 2):
        assert (
            client.post(
                "/api/plugins/notifications",
                headers=_auth(keys["drp-alerts"]),
                json={"event_type": "drp.alert", "dedupe_key": f"D-{idx}", "title": f"Daily {idx}"},
            ).status_code
            == 201
        )

    # Re-sending an existing dedupe_key still replays 200 duplicate cleanly
    dup = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["drp-alerts"]),
        json={"event_type": "drp.alert", "dedupe_key": "D-1", "title": "Daily 1"},
    )
    assert dup.status_code == 200
    assert dup.json()["created"] is False

    day_blocked = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["drp-alerts"]),
        json={"event_type": "drp.alert", "dedupe_key": "D-3", "title": "Daily 3"},
    )
    assert day_blocked.status_code == 429
    assert day_blocked.json()["code"] == "notification_rate_limited"
    assert day_blocked.json()["window"] == "day"


def test_pending_queue_quota_and_storage_quota(notif_env):
    client, keys, _ = notif_env
    assert (
        client.put(
            "/api/plugins/vti-report-converter",
            headers=_auth(keys["admin"]),
            json={
                "notify_policy": {
                    "max_pending": 2,
                    "max_storage_mb": 1,
                    "allowed_extensions": [".docx", ".txt"],
                }
            },
        ).status_code
        == 200
    )

    nids: list[str] = []
    for idx in (1, 2):
        res = client.post(
            "/api/plugins/notifications",
            headers=_auth(keys["vti-report-converter"]),
            json={"event_type": "vti.new_report", "dedupe_key": f"P-{idx}", "title": f"Pending {idx}", "review_status": "pending"},
        )
        assert res.status_code == 201
        nids.append(res.json()["notification"]["notification_id"])

    # 3rd pending exceeds max_pending=2 -> 429 pending_queue_full
    q_full = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["vti-report-converter"]),
        json={"event_type": "vti.new_report", "dedupe_key": "P-3", "title": "Pending 3", "review_status": "pending"},
    )
    assert q_full.status_code == 429
    assert q_full.json()["code"] == "pending_queue_full"

    # Rejecting one pending item frees a slot
    assert client.post(f"/api/plugins/notifications/{nids[0]}/reject", headers=_auth(keys["admin"]), json={}).status_code == 200
    assert (
        client.post(
            "/api/plugins/notifications",
            headers=_auth(keys["vti-report-converter"]),
            json={"event_type": "vti.new_report", "dedupe_key": "P-3", "title": "Pending 3", "review_status": "pending"},
        ).status_code
        == 201
    )

    # Cumulative storage quota (max_storage_mb=1 -> two 600 KB text files exceed 1 MiB)
    chunk = ("Dong du lieu bao cao MTI.\n" * 24000).encode("utf-8")  # ~600 KB valid text
    assert len(chunk) > 550_000
    ok_file = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["vti-report-converter"]),
        json={
            "event_type": "vti.note",
            "dedupe_key": "S-1",
            "title": "Big txt 1",
            "artifact_filename": "part1.txt",
            "artifact_content_b64": base64.b64encode(chunk).decode("ascii"),
            "review_status": "none",
        },
    )
    assert ok_file.status_code == 201

    disk_full = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["vti-report-converter"]),
        json={
            "event_type": "vti.note",
            "dedupe_key": "S-2",
            "title": "Big txt 2",
            "artifact_filename": "part2.txt",
            "artifact_content_b64": base64.b64encode(chunk).decode("ascii"),
            "review_status": "none",
        },
    )
    assert disk_full.status_code == 413
    assert disk_full.json()["code"] == "plugin_storage_quota_exceeded"


def test_disabled_plugin_blocked_and_payload_limits(notif_env):
    client, keys, _ = notif_env

    # Payload field length limits
    assert (
        client.post(
            "/api/plugins/notifications",
            headers=_auth(keys["drp-alerts"]),
            json={"event_type": "drp.alert", "title": "x" * 301},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/plugins/notifications",
            headers=_auth(keys["drp-alerts"]),
            json={"event_type": "drp.alert", "title": "Valid", "message": "m" * 4001},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/plugins/notifications",
            headers=_auth(keys["drp-alerts"]),
            json={"event_type": "invalid space!", "title": "Valid"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/plugins/notifications",
            headers=_auth(keys["drp-alerts"]),
            json={"event_type": "drp.alert", "title": "Valid", "metadata": {"blob": "a" * 17000}},
        ).status_code
        == 400
    )

    # Admin disables drp-alerts -> immediately rejected (401 on inactive key or 403 plugin_disabled via DB/admin)
    assert (
        client.put(
            "/api/plugins/drp-alerts",
            headers=_auth(keys["admin"]),
            json={"enabled": False},
        ).status_code
        == 200
    )
    # Using admin or plugin key cannot push to disabled plugin
    disabled_admin = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["admin"]),
        json={"plugin_id": "drp-alerts", "event_type": "drp.alert", "title": "After disable"},
    )
    assert disabled_admin.status_code == 403
    assert disabled_admin.json()["code"] == "plugin_disabled"

    # Using plugin key after disable is rejected immediately at auth layer (400 Invalid or inactive API Key) or plugin gate (401/403)
    disabled_plugin = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["drp-alerts"]),
        json={"event_type": "drp.alert", "title": "After disable"},
    )
    assert disabled_plugin.status_code in (400, 401, 403)


def test_least_privilege_policy_and_notification_extension_whitelist(notif_env):
    client, keys, _ = notif_env

    # drp-alerts default policy: plain text allowed, pending review & attachments denied (403)
    assert (
        client.post(
            "/api/plugins/notifications",
            headers=_auth(keys["drp-alerts"]),
            json={"event_type": "drp.schedule_failed", "dedupe_key": "DRP-OK", "severity": "high", "title": "Run failed"},
        ).status_code
        == 201
    )
    deny_pending = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["drp-alerts"]),
        json={"event_type": "drp.new", "title": "Try pending", "review_status": "pending"},
    )
    assert deny_pending.status_code == 403
    assert deny_pending.json()["code"] == "plugin_policy_denied"

    deny_attach = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["drp-alerts"]),
        json={
            "event_type": "drp.file",
            "title": "Try attachment",
            "artifact_filename": "report.txt",
            "artifact_content_b64": base64.b64encode(b"hello world").decode("ascii"),
        },
    )
    assert deny_attach.status_code == 403
    assert deny_attach.json()["code"] == "plugin_policy_denied"

    # Notification whitelist excludes .png even when allow_attachments is enabled
    assert (
        client.put(
            "/api/plugins/drp-alerts",
            headers=_auth(keys["admin"]),
            json={"notify_policy": {"allow_attachments": True, "allow_pending_review": True}},
        ).status_code
        == 200
    )
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    deny_png = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["drp-alerts"]),
        json={
            "event_type": "drp.img",
            "title": "PNG blocked on notif",
            "artifact_filename": "shot.png",
            "artifact_content_b64": base64.b64encode(png_bytes).decode("ascii"),
        },
    )
    assert deny_png.status_code == 400
    assert deny_png.json()["code"] == "file_spoofing_blocked"

    # .docx allowed once enabled
    ok_docx = client.post(
        "/api/plugins/notifications",
        headers=_auth(keys["drp-alerts"]),
        json={
            "event_type": "drp.report",
            "dedupe_key": "DRP-DOCX-1",
            "title": "DRP Docx",
            "artifact_filename": "drp.docx",
            "artifact_content_b64": base64.b64encode(_make_docx_bytes("DRP report")).decode("ascii"),
            "review_status": "pending",
        },
    )
    assert ok_docx.status_code == 201
