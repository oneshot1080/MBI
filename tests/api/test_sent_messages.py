"""Tests for Telegram sent message persistence and admin API endpoints."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

from starlette.testclient import TestClient

from mbi.adapters.state.alert_tracker import (
    SQLiteAlertTracker,
    backfill_sent_messages_from_alert_tracker,
    ensure_alert_tracker_table,
    get_sent_telegram_message,
    list_sent_telegram_messages,
    record_sent_telegram_message,
)
from mbi.application.publishing.realtime_alert import (
    PublishRealtimeIncidentAlertUseCase,
    RealtimeIncidentAlert,
)
from mbi_api.app import app


class _StubNotifier:
    destination_chat = "-1001234567890"

    def __init__(self) -> None:
        self.seq = 500
        self.sent: list[tuple[str, int | None]] = []

    async def send_html(
        self, text: str, disable_preview: bool = True, reply_to_message_id: int | None = None
    ) -> int:
        self.seq += 1
        self.sent.append((text, reply_to_message_id))
        return self.seq

    async def send_document(self, filename: str, content: bytes, caption: str = "") -> int:
        self.seq += 1
        return self.seq


def test_realtime_alert_persists_full_html_and_reply_chain(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite"
    tracker = SQLiteAlertTracker(db_path)
    notifier = _StubNotifier()
    uc = PublishRealtimeIncidentAlertUseCase()

    new_alert = RealtimeIncidentAlert(
        incident_id="inc-1001",
        is_new=True,
        category="vulnerability",
        vuln_cve="CVE-2026-99999",
        vuln_type="RCE",
        targets="Example Server",
        cvss="9.8",
        summary="Critical RCE in Example Server.",
        source_link="https://example.com/advisory",
    )
    upd_alert = RealtimeIncidentAlert(
        incident_id="inc-1001",
        is_new=False,
        category="update",
        summary="Vendor released emergency patch 2.1.4.",
        source_link="https://example.com/patch",
    )

    assert asyncio.run(uc.execute(new_alert, notifier, tracker=tracker)) is True
    assert asyncio.run(uc.execute(upd_alert, notifier, tracker=tracker)) is True

    listing = list_sent_telegram_messages(db_path)
    assert listing["total"] == 2
    assert listing["stats"]["with_content"] == 2
    assert listing["stats"]["metadata_only"] == 0
    assert listing["stats"]["by_kind"]["realtime_new"] == 1
    assert listing["stats"]["by_kind"]["realtime_update"] == 1

    # Most recent first -> update replying to initial alert (#501)
    latest = listing["messages"][0]
    assert latest["message_kind"] == "realtime_update"
    assert latest["reply_to_message_id"] == 501
    assert latest["chat_id"] == "-1001234567890"
    assert latest["has_content"] is True

    detail = get_sent_telegram_message(db_path, latest["id"])
    assert detail is not None
    assert "Vendor released emergency patch 2.1.4." in detail["content_html"]
    assert "<b>Cập nhật:</b>" in detail["content_html"]


def test_legacy_backfill_is_idempotent_and_preserves_full_content(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite"
    conn = sqlite3.connect(db_path)
    with conn:
        conn.execute(
            "CREATE TABLE incidents (incident_id TEXT PRIMARY KEY, first_seen_at TEXT, "
            "last_seen_at TEXT, identity_json TEXT, current_facts_json TEXT)"
        )
        conn.execute(
            "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
            (
                "inc-0001",
                "2026-11-01T00:00:00Z",
                "2026-11-01T00:00:00Z",
                json.dumps(["CVE-2026-12345", "Acme; Gateway"]),
                json.dumps([{"type": "summary", "value": "Critical gateway bypass"}]),
            ),
        )
        ensure_alert_tracker_table(conn)
        conn.execute(
            "INSERT INTO incident_published_alerts VALUES (?, ?, ?, ?)",
            ("inc-0001", 101, "new", "2026-11-01T01:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO incident_published_alerts VALUES (?, ?, ?, ?)",
            ("inc-0001", 102, "update", "2026-11-01T02:00:00+00:00"),
        )
    conn.close()

    first = backfill_sent_messages_from_alert_tracker(db_path)
    second = backfill_sent_messages_from_alert_tracker(db_path)
    assert first == 2
    assert second == 0

    listing = list_sent_telegram_messages(db_path)
    assert listing["total"] == 2
    assert listing["stats"]["metadata_only"] == 2
    by_msg = {m["telegram_message_id"]: m for m in listing["messages"]}
    assert by_msg[101]["message_kind"] == "realtime_new"
    assert "CVE-2026-12345" in by_msg[101]["title"]
    assert by_msg[102]["reply_to_message_id"] == 101


def test_sent_messages_api_endpoints(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "state.sqlite"
    rec1 = record_sent_telegram_message(
        db_path,
        telegram_message_id=701,
        message_kind="morning_digest",
        chat_id="-100999",
        title="Bản tin sáng 19/11",
        content_html="<b>Bản tin sáng</b>: 3 sự cố nghiêm trọng",
    )
    rec2 = record_sent_telegram_message(
        db_path,
        telegram_message_id=702,
        message_kind="morning_digest_doc",
        chat_id="-100999",
        title="MTI Morning Threat Digest",
        attachment_filename="mti_morning_digest.md",
        attachment_content="# Morning Digest\n\n- CVE-2026-99999",
    )
    assert rec1 is not None and rec2 is not None

    monkeypatch.setenv("MBI_AUTH_ENABLED", "0")
    monkeypatch.setattr("mbi_api.routes.sent_messages._resolve_profile_database", lambda _pid: db_path)
    monkeypatch.setattr("mbi_api.routes.sent_messages._destination_chat", lambda _pid: "-100999")

    client = TestClient(app)

    resp = client.get("/api/profiles/mti/sent-messages")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert body["destination_chat"] == "-100999"
    assert body["stats"]["with_content"] == 2

    # Filter by attachment
    att = client.get("/api/profiles/mti/sent-messages?kind=attachment")
    assert att.status_code == 200
    assert att.json()["total"] == 1
    assert att.json()["messages"][0]["attachment_filename"] == "mti_morning_digest.md"

    # Search by text
    search = client.get("/api/profiles/mti/sent-messages?q=nghiêm trọng")
    assert search.status_code == 200
    assert search.json()["total"] == 1
    assert search.json()["messages"][0]["telegram_message_id"] == 701

    # Detail endpoint
    detail = client.get(f"/api/profiles/mti/sent-messages/{rec2}")
    assert detail.status_code == 200
    assert "# Morning Digest" in detail.json()["attachment_content"]

    missing = client.get("/api/profiles/mti/sent-messages/999999")
    assert missing.status_code == 404
