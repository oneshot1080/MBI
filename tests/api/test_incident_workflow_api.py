import pytest

from mbi_api.app import app
from tests.api.test_mbi_api import AsgiClient
from tests.application.test_incident_workflow import seed


@pytest.mark.asyncio
async def test_detail_never_marks_an_unseen_update_read(tmp_path, monkeypatch):
    import sqlite3

    from mbi.adapters.state import incident_management
    from mbi.adapters.state.incident_workflow import mark_read, unread_state

    db = tmp_path / "db.sqlite"
    seed(db)
    monkeypatch.setattr("mbi_api.routes.incidents._resolve_profile_database", lambda pid: db)
    original = incident_management.get_incident_detail

    def concurrent_update(*args):
        detail = original(*args)
        with sqlite3.connect(db) as c:
            c.execute("INSERT INTO incident_revisions VALUES('new','a','2026-01-02','[]',1)")
        return detail

    monkeypatch.setattr(incident_management, "get_incident_detail", concurrent_update)
    response = await AsgiClient(app).request("GET", "/api/profiles/mti/incidents/a")
    mark_read(db, "a", response.json()["read_state"]["sequence"])
    assert unread_state(db, "a")["unread"]


@pytest.mark.asyncio
async def test_review_read_preview_and_undo_endpoints(tmp_path, monkeypatch):
    db = tmp_path / "db.sqlite"
    seed(db)
    monkeypatch.setattr(
        "mbi_api.routes.incidents._resolve_profile_database",
        lambda pid: db if pid == "mti" else None,
    )
    client = AsgiClient(app)
    base = "/api/profiles/mti/incidents"
    response = await client.request("GET", base + "/review")
    assert response.status_code == 200
    item = response.json()["items"][0]
    response = await client.request(
        "POST",
        base + "/review/1",
        json_data={"action": "ignore", "reason": "check", "version": item["version"]},
    )
    assert response.status_code == 200
    preview = await client.request(
        "POST", base + "/merge/preview", json_data={"canonical_id": "a", "merge_ids": ["b"]}
    )
    assert preview.status_code == 200
    response = await client.request(
        "POST",
        base + "/merge",
        json_data={
            **preview.json()["args"],
            "version": preview.json()["version"],
            "reason": "same",
        },
    )
    assert response.status_code == 200
    operation_id = response.json()["operation_id"]
    response = await client.request("GET", base + "/b")
    assert response.json()["incident_id"] == "a"
    response = await client.request(
        "POST", base + "/operations/" + operation_id + "/undo", json_data={}
    )
    assert response.status_code == 200
    assert (await client.request("POST", base + "/merge", json_data=[])).status_code == 400
    assert (await client.request("GET", "/api/profiles/sni/incidents/review")).status_code == 404


@pytest.mark.asyncio
async def test_backup_includes_jobs_as_a_separate_verified_snapshot(tmp_path, monkeypatch):
    from pathlib import Path

    from mbi_api.job_store import JobStore

    db = tmp_path / "state.sqlite"
    seed(db)
    jobs = JobStore(tmp_path / "jobs.sqlite")
    monkeypatch.setattr("mbi_api.routes.incidents._resolve_profile_database", lambda pid: db)
    monkeypatch.setattr("mbi_api.job_store.get_job_store", lambda: jobs)
    result = (
        await AsgiClient(app).request("POST", "/api/profiles/mti/incidents/backup", json_data={})
    ).json()
    assert result["restore_verified"]
    assert result["jobs"]["restore_verified"]
    assert Path(result["jobs"]["path"]).is_file()


@pytest.mark.asyncio
async def test_auto_promote_and_dismiss_legacy_api(tmp_path, monkeypatch):
    db = tmp_path / "state.sqlite"
    seed(db)
    monkeypatch.setattr("mbi_api.routes.incidents._resolve_profile_database", lambda pid: db if pid == "mti" else None)
    client = AsgiClient(app)

    res_promote = await client.request("POST", "/api/profiles/mti/incidents/auto-promote", json_data={"hours": 72})
    assert res_promote.status_code == 200
    assert "promoted_count" in res_promote.json()

    res_dismiss = await client.request("POST", "/api/profiles/mti/incidents/dismiss-legacy", json_data={"older_than_hours": 72})
    assert res_dismiss.status_code == 200
    assert "dismissed_count" in res_dismiss.json()


@pytest.mark.asyncio
async def test_review_approvals_immediately_broadcast_to_telegram(tmp_path, monkeypatch):
    import json
    import sqlite3

    from mbi.adapters.publishing.telegram import TelegramNotifierConfig
    from mbi.adapters.state.alert_tracker import SQLiteAlertTracker, list_sent_telegram_messages

    db = tmp_path / "state.sqlite"
    seed(db)
    # Seed 2 extra unassigned uncertain observations for promote & link tests
    with sqlite3.connect(db) as c:
        c.execute(
            "INSERT INTO observations VALUES(?,?,?,?,?)",
            (
                2,
                None,
                json.dumps({
                    "identifiers": ["CVE-2026-55555"],
                    "vendors_products": ["Acme; EdgeGW"],
                    "matched_rule_ids": ["rce-lpe-vulnerability"],
                    "facts": [{
                        "type": "impact",
                        "value": "Remote code execution on Acme EdgeGW",
                        "claim_status": "confirmed",
                        "evidence": ["Remote code execution on Acme EdgeGW"],
                    }],
                }),
                "uncertain",
                json.dumps({"canonical_url": "https://t.me/c/1/2", "candidate_ids": []}),
            ),
        )
        c.execute(
            "INSERT INTO observations VALUES(?,?,?,?,?)",
            (
                3,
                None,
                json.dumps({
                    "identifiers": ["CVE-2026-11111"],
                    "vendors_products": ["Acme; Portal"],
                    "matched_rule_ids": ["rce-lpe-vulnerability"],
                    "facts": [{
                        "type": "patch",
                        "value": "Vendor released emergency hotfix 4.2.1",
                        "claim_status": "confirmed",
                        "evidence": ["Vendor released emergency hotfix 4.2.1"],
                    }],
                }),
                "uncertain",
                json.dumps({"canonical_url": "https://t.me/c/1/3", "candidate_ids": ["a"]}),
            ),
        )
    # Record an initial Telegram alert for existing incident "a" so link replies to it
    SQLiteAlertTracker(db).record_alert("a", 888, alert_type="new", chat_id="-100777", content_html="<b>Initial A</b>")

    sent_calls: list[dict[str, object]] = []

    class _FakeNotifier:
        destination_chat = "-100777"

        def __init__(self) -> None:
            self.seq = 900

        async def send_html(self, text: str, disable_preview: bool = True, reply_to_message_id: int | None = None) -> int:
            self.seq += 1
            sent_calls.append({"msg_id": self.seq, "text": text, "reply_to": reply_to_message_id})
            return self.seq

    fake_notifier = _FakeNotifier()
    monkeypatch.setattr("mbi_api.routes.incidents._resolve_profile_database", lambda pid: db if pid == "mti" else None)
    monkeypatch.setattr(
        "mbi_api.routes.incidents._resolve_telegram_notifier_config",
        lambda pid: TelegramNotifierConfig(bot_token="tok", destination_chat="-100777"),
    )
    monkeypatch.setattr("mbi_api.routes.incidents._create_review_telegram_notifier", lambda cfg, http: fake_notifier)

    client = AsgiClient(app)
    base = "/api/profiles/mti/incidents"

    # 1. Review action=create -> sends new incident alert immediately
    queue_items = {it["message_id"]: it for it in (await client.request("GET", base + "/review")).json()["items"]}
    res_create = await client.request(
        "POST",
        base + "/review/1",
        json_data={"action": "create", "reason": "Confirmed by operator", "version": queue_items[1]["version"]},
    )
    assert res_create.status_code == 200
    body_create = res_create.json()
    assert body_create["telegram_alert"]["sent"] is True
    assert body_create["telegram_alert"]["alert_type"] == "new"
    assert len(sent_calls) == 1
    assert sent_calls[-1]["reply_to"] is None

    # 2. Review action=link -> sends update alert replying to initial Telegram message #888
    res_link = await client.request(
        "POST",
        base + "/review/3",
        json_data={
            "action": "link",
            "reason": "Same incident",
            "version": queue_items[3]["version"],
            "incident_id": "a",
        },
    )
    assert res_link.status_code == 200
    body_link = res_link.json()
    assert body_link["telegram_alert"]["sent"] is True
    assert body_link["telegram_alert"]["alert_type"] == "update"
    assert len(sent_calls) == 2
    assert sent_calls[-1]["reply_to"] == 888
    assert "Cập nhật:" in str(sent_calls[-1]["text"])

    # 3. Promote single observation -> sends new incident alert immediately
    res_promote = await client.request("POST", base + "/promote", json_data={"message_id": 2})
    assert res_promote.status_code == 200
    body_promote = res_promote.json()
    assert body_promote["telegram_alert"]["sent"] is True
    assert body_promote["telegram_alert"]["alert_type"] == "new"
    assert len(sent_calls) == 3
    assert "CVE-2026-55555" in str(sent_calls[-1]["text"])

    # Verify all 3 newly sent alerts are persisted in telegram_sent_messages
    archived = list_sent_telegram_messages(db)
    assert archived["stats"]["with_content"] == 4  # 1 initial + 3 newly sent


@pytest.mark.asyncio
async def test_review_approval_survives_telegram_delivery_error(tmp_path, monkeypatch):
    from mbi.adapters.publishing.telegram import TelegramNotifierConfig

    db = tmp_path / "state.sqlite"
    seed(db)

    class _FailingNotifier:
        destination_chat = "-100777"

        async def send_html(self, text: str, disable_preview: bool = True, reply_to_message_id: int | None = None) -> int:
            raise RuntimeError("Telegram network timeout")

    monkeypatch.setattr("mbi_api.routes.incidents._resolve_profile_database", lambda pid: db if pid == "mti" else None)
    monkeypatch.setattr(
        "mbi_api.routes.incidents._resolve_telegram_notifier_config",
        lambda pid: TelegramNotifierConfig(bot_token="tok", destination_chat="-100777"),
    )
    monkeypatch.setattr("mbi_api.routes.incidents._create_review_telegram_notifier", lambda cfg, http: _FailingNotifier())

    client = AsgiClient(app)
    base = "/api/profiles/mti/incidents"
    item = (await client.request("GET", base + "/review")).json()["items"][0]

    res = await client.request(
        "POST",
        base + "/review/1",
        json_data={"action": "create", "reason": "Approve", "version": item["version"]},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["incident_id"].startswith("inc-review-")
    assert body["telegram_alert"]["sent"] is False
    assert "Telegram network timeout" in body["telegram_alert"]["error"]


@pytest.mark.asyncio
async def test_review_queue_enforces_72h_and_auto_dismisses_expired(tmp_path, monkeypatch):
    import json
    import sqlite3
    from datetime import UTC, datetime, timedelta

    db = tmp_path / "state.sqlite"
    seed(db)
    now = datetime.now(UTC)
    old_iso = (now - timedelta(hours=96)).isoformat().replace("+00:00", "Z")
    recent_iso = (now - timedelta(hours=12)).isoformat().replace("+00:00", "Z")

    with sqlite3.connect(db) as c:
        c.execute(
            "INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json) VALUES (?, NULL, ?, 'uncertain', ?)",
            (9001, json.dumps({"summary": "Old expired item"}), json.dumps({"published_at": old_iso, "reason_codes": ["uncertain"]})),
        )
        c.execute(
            "INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json) VALUES (?, NULL, ?, 'uncertain', ?)",
            (9002, json.dumps({"summary": "Recent item"}), json.dumps({"published_at": recent_iso, "reason_codes": ["uncertain"]})),
        )

    monkeypatch.setattr("mbi_api.routes.incidents._resolve_profile_database", lambda pid: db if pid == "mti" else None)
    client = AsgiClient(app)

    # Even if caller passes a larger hours param, endpoint caps to 72h and auto-dismisses >72h items
    res = await client.request("GET", "/api/profiles/mti/incidents/review?hours=999")
    assert res.status_code == 200
    msg_ids = [it["message_id"] for it in res.json()["items"]]
    assert 9002 in msg_ids
    assert 9001 not in msg_ids

    with sqlite3.connect(db) as c:
        row = c.execute("SELECT action FROM observation_reviews WHERE message_id = 9001").fetchone()
    assert row is not None and row[0] == "ignore"


