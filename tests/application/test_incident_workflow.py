"""Workflow contracts exercise SQLite transactions, legacy rows and races."""

import json
import sqlite3

import pytest

from mbi.adapters.state.sqlite_store import SQLiteOperationalStore


def seed(db):
    SQLiteOperationalStore(db).initialize()
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO incidents VALUES ('a','2026-01-01','2026-01-01','[]','[]')")
        c.execute("INSERT INTO incidents VALUES ('b','2026-01-01','2026-01-01','[]','[]')")
        c.execute(
            "INSERT INTO observations VALUES (1,NULL,?,'uncertain',?)",
            (
                json.dumps({"identifiers": []}),
                json.dumps({"candidate_ids": ["a", "b"], "reason_codes": ["ambiguous_identity"]}),
            ),
        )
        c.execute("INSERT INTO checkpoint VALUES (1,99,'2026-01-01')")
    c.close()


def test_review_create_indexes_identity_and_rule_ownership(tmp_path):
    from datetime import UTC, datetime

    from mbi.adapters.state.incident_workflow import list_review_queue, review_observation
    from mbi.domain.incidents import ObservationFeatures

    db = tmp_path / "db.sqlite"
    seed(db)
    features = {
        "identifiers": ["CVE-2026-1234"],
        "actors": ["Example Actor"],
        "matched_rule_ids": ["r"],
        "identity_by_rule": {"r": {"actor": "Example Actor"}},
        "facts": [],
    }
    with sqlite3.connect(db) as c:
        c.execute("UPDATE observations SET features_json=?", (json.dumps(features),))
    item = list_review_queue(db)["items"][0]
    result = review_observation(db, 1, action="create", reason="verified", version=item["version"])
    incoming = ObservationFeatures(
        2,
        (),
        ("Example Actor",),
        (),
        (),
        (),
        None,
        (),
        (),
        (),
        "unknown",
        0.8,
        identity_by_rule={"r": {"actor": "Example Actor"}},
    )
    repository = SQLiteOperationalStore(db).incidents
    assert (
        repository.candidates(incoming, datetime.now(UTC), "r", identity_fields=("actor",))[
            0
        ].incident_id
        == result["incident_id"]
    )
    assert (
        repository.candidates(incoming, datetime.now(UTC))[0].incident_id == result["incident_id"]
    )


def test_unknown_fact_is_reviewed_for_every_decision(tmp_path):
    from mbi.adapters.state.incident_workflow import list_review_queue

    db = tmp_path / "db.sqlite"
    seed(db)
    with sqlite3.connect(db) as c:
        c.execute(
            "UPDATE observations SET incident_id='a',decision='new_incident',features_json=?,audit_json=?",
            (
                json.dumps(
                    {
                        "identifiers": ["CVE-2026-1234"],
                        "facts": [{"type": "impact", "claim_status": "unknown"}],
                    }
                ),
                json.dumps({"candidate_ids": ["a"]}),
            ),
        )
    item = list_review_queue(db, reason="unknown_fact")["items"][0]
    assert item["reasons"] == ["unknown_fact"]


def test_jobs_backup_can_be_restored_offline(tmp_path):
    from api.job_store import JobStore
    from mbi.adapters.state.local_backup import backup_database
    from scripts.ops.restore_local_state import restore_local_state

    target = tmp_path / "data/admin/jobs.sqlite"
    target.parent.mkdir(parents=True)
    JobStore(target)
    backup = tmp_path / "jobs-backup.sqlite"
    backup_database(target, backup, profile_id="admin-jobs")
    result = restore_local_state(tmp_path, "admin-jobs", backup)
    assert result["restored"] == str(target.resolve())
    with sqlite3.connect(target) as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_offline_restore_checks_configured_pipeline_lock(tmp_path):
    from filelock import FileLock

    from mbi.adapters.state.local_backup import backup_database
    from scripts.ops.restore_local_state import restore_local_state

    db = tmp_path / "data/mti/state.sqlite"
    db.parent.mkdir(parents=True)
    seed(db)
    config = tmp_path / "config/profiles/mti"
    config.mkdir(parents=True)
    lock_dir = db.parent / "locks"
    lock_dir.mkdir()
    (config / "runtime.toml").write_text(
        f'[runtime]\ndatabase = "{db.as_posix()}"\nlock_directory = "{lock_dir.as_posix()}"\n'
    )
    backup = tmp_path / "backup.sqlite"
    backup_database(db, backup, profile_id="mti")
    with FileLock(lock_dir / "run.lock"):
        with pytest.raises(ValueError, match="running"):
            restore_local_state(tmp_path, "mti", backup)


def test_backup_is_consistent_and_manifest_verified(tmp_path):
    from mbi.adapters.state.local_backup import backup_database, restore_database

    db = tmp_path / "db.sqlite"
    seed(db)
    backup = tmp_path / "backup.sqlite"
    info = backup_database(db, backup, profile_id="mti")
    assert info["checkpoint"] == 99
    restored = tmp_path / "restored.sqlite"
    restore_database(backup, restored)
    with sqlite3.connect(restored) as c:
        assert c.execute("SELECT message_id FROM checkpoint").fetchone()[0] == 99
    backup.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="hash"):
        restore_database(backup, tmp_path / "bad.sqlite")


def test_review_queue_has_unassigned_and_preserves_machine_audit(tmp_path):
    from mbi.adapters.state.incident_workflow import list_review_queue, review_observation

    db = tmp_path / "db.sqlite"
    seed(db)
    page = list_review_queue(db)
    assert page["items"][0]["message_id"] == 1
    item = page["items"][0]
    review_observation(
        db, 1, action="ignore", reason="insufficient evidence", version=item["version"]
    )
    assert list_review_queue(db)["total"] == 0
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT decision FROM observations").fetchone()[0] == "uncertain"
        assert c.execute("SELECT COUNT(*) FROM observation_reviews").fetchone()[0] == 1
    with pytest.raises(ValueError, match="changed"):
        review_observation(db, 1, action="ignore", reason="again", version=item["version"])


def test_unread_sequence_survives_race_and_ignores_duplicate(tmp_path):
    from mbi.adapters.state.incident_workflow import mark_read, unread_state

    db = tmp_path / "db.sqlite"
    seed(db)
    before = unread_state(db, "a")
    assert before["unread"]
    with sqlite3.connect(db) as c:
        c.execute("UPDATE incidents SET last_seen_at='2026-01-02' WHERE incident_id='a'")
    assert unread_state(db, "a")["sequence"] == before["sequence"]
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO incident_revisions VALUES ('r','a','2026-01-03','[]',1)")
    mark_read(db, "a", before["sequence"])
    assert unread_state(db, "a")["unread"]
    mark_read(db, "a", unread_state(db, "a")["sequence"])
    assert not unread_state(db, "a")["unread"]


def test_merge_preview_undo_and_stale_guard(tmp_path):
    from mbi.adapters.state.incident_workflow import (
        apply_operation,
        preview_operation,
        resolve_redirect,
        undo_operation,
    )

    db = tmp_path / "db.sqlite"
    seed(db)
    args = {"canonical_id": "a", "merge_ids": ["b"]}
    preview = preview_operation(db, "merge", args)
    result = apply_operation(db, "merge", args, version=preview["version"], reason="same incident")
    assert resolve_redirect(db, "b") == "a"
    undo_operation(db, result["operation_id"])
    assert resolve_redirect(db, "b") == "b"
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 2
        assert c.execute("SELECT message_id FROM checkpoint").fetchone()[0] == 99
    preview = preview_operation(db, "merge", args)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE incidents SET last_seen_at='2026-01-04' WHERE incident_id='b'")
    with pytest.raises(ValueError, match="changed"):
        apply_operation(db, "merge", args, version=preview["version"], reason="same incident")


def test_undo_refuses_intervening_update(tmp_path):
    from mbi.adapters.state.incident_workflow import (
        apply_operation,
        preview_operation,
        undo_operation,
    )

    db = tmp_path / "db.sqlite"
    seed(db)
    args = {"canonical_id": "a", "merge_ids": ["b"]}
    preview = preview_operation(db, "merge", args)
    result = apply_operation(db, "merge", args, version=preview["version"], reason="same incident")
    with sqlite3.connect(db) as c:
        c.execute("UPDATE incidents SET current_facts_json='[{}]' WHERE incident_id='a'")
    with pytest.raises(ValueError, match="changed"):
        undo_operation(db, result["operation_id"])


def test_v6_upgrade_preserves_checkpoint_and_legacy_is_read(tmp_path):
    from mbi.adapters.state.incident_workflow import unread_state
    from mbi.adapters.state.sqlite_schema import SCHEMA_STATEMENTS

    db = tmp_path / "v6.sqlite"
    with sqlite3.connect(db) as c:
        for sql in SCHEMA_STATEMENTS:
            if any(
                word in sql
                for word in (
                    "incident_changes",
                    "incident_reads",
                    "observation_reviews",
                    "incident_operations",
                    "incident_redirects",
                    "workflow_",
                )
            ):
                continue
            c.execute(sql)
        c.execute("INSERT INTO schema_metadata VALUES(6)")
        c.execute("INSERT INTO checkpoint VALUES(1,123,'2026-01-01')")
        c.execute("INSERT INTO incidents VALUES('old','2026-01-01','2026-01-01','[]','[]')")
    SQLiteOperationalStore(db).initialize()
    assert not unread_state(db, "old")["unread"]
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT message_id FROM checkpoint").fetchone()[0] == 123


def test_audit_never_changes_source_database(tmp_path):
    import hashlib

    from scripts.ops.audit_local_incidents import audit_database

    db = tmp_path / "db.sqlite"
    seed(db)
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    result = audit_database(db)
    assert result["quality"]["observations"] == 1
    assert result["quality"]["multiple_candidates"] == 1
    assert result["accuracy"] is None
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_sql_page_is_stable_and_matches_unread_state(tmp_path):
    from mbi.adapters.state.incident_query import select_incident_page
    from mbi.adapters.state.incident_workflow import mark_read, unread_state

    db = tmp_path / "db.sqlite"
    seed(db)
    page = select_incident_page(db, limit=1, sort="latest")
    assert page["ids"] == ["b"]
    second = select_incident_page(db, limit=1, sort="latest", after=page["next_key"])
    assert second["ids"] == ["a"]
    mark_read(db, "b", unread_state(db, "b")["sequence"])
    assert select_incident_page(db, limit=10, sort="latest", unread=True)["ids"] == ["a"]


def test_offline_restore_refuses_running_console_and_retains_previous_state(tmp_path):
    from filelock import FileLock

    from mbi.adapters.state.local_backup import backup_database
    from scripts.ops.restore_local_state import restore_local_state

    root = tmp_path / "local"
    db = root / "data/mti/state.sqlite"
    db.parent.mkdir(parents=True)
    seed(db)
    config = root / "config/profiles/mti"
    config.mkdir(parents=True)
    (config / "runtime.toml").write_text('[runtime]\ndatabase = "' + db.as_posix() + '"\n')
    backup = tmp_path / "backup.sqlite"
    backup_database(db, backup, profile_id="mti")
    with sqlite3.connect(db) as c:
        c.execute("UPDATE checkpoint SET message_id=200")
    c.close()
    lock = root / "data/admin/.console.lock"
    lock.parent.mkdir(parents=True)
    with FileLock(lock):
        with pytest.raises(ValueError, match="running"):
            restore_local_state(root, "mti", backup)
    result = restore_local_state(root, "mti", backup)
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT message_id FROM checkpoint").fetchone()[0] == 99
    with sqlite3.connect(result["previous_backup"]) as c:
        assert c.execute("SELECT message_id FROM checkpoint").fetchone()[0] == 200


def test_excluded_observations_are_not_in_review_queue(tmp_path):
    from mbi.adapters.state.incident_workflow import list_review_queue

    db = tmp_path / "db.sqlite"
    seed(db)
    with sqlite3.connect(db) as c:
        c.execute(
            "INSERT INTO observations VALUES (2,NULL,?,'excluded',?)",
            (
                json.dumps({
                    "identifiers": [],
                    "facts": [{"type": "topic", "claim_status": "unknown"}],
                    "matched_rule_ids": [],
                }),
                json.dumps({"decision_kind": "excluded", "reason_codes": ["non_security_noise"], "candidate_ids": []}),
            ),
        )
    c.close()

    queue = list_review_queue(db)
    assert queue["total"] == 1
    assert [item["message_id"] for item in queue["items"]] == [1]
    assert all(item["decision"] != "excluded" for item in queue["items"])


def test_merge_incidents_records_redirect_and_review_link_resolves_stale_candidate(tmp_path):
    from mbi.adapters.state.incident_management import merge_incidents
    from mbi.adapters.state.incident_workflow import (
        list_review_queue,
        resolve_redirect,
        review_observation,
    )

    db = tmp_path / "db.sqlite"
    SQLiteOperationalStore(db).initialize()
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO incidents VALUES ('inc-000010','2026-01-01','2026-01-01','[]','[]')")
        c.execute("INSERT INTO incidents VALUES ('inc-000020','2026-01-01','2026-01-01','[]','[]')")
        c.execute(
            "INSERT INTO observations VALUES (10,'inc-000010',?,'new_incident',?)",
            (json.dumps({"identifiers": ["CVE-2026-1"]}), json.dumps({})),
        )
        c.execute(
            "INSERT INTO observations VALUES (20,'inc-000020',?,'new_incident',?)",
            (json.dumps({"identifiers": ["CVE-2026-1"]}), json.dumps({})),
        )
        c.execute(
            "INSERT INTO observations VALUES (30,NULL,?,'uncertain',?)",
            (
                json.dumps({"identifiers": ["CVE-2026-1"]}),
                json.dumps({"candidate_ids": ["inc-000020"], "reason_codes": ["unknown_fact_type"]}),
            ),
        )
    c.close()

    merge_incidents(db, "inc-000010", ["inc-000020"])
    assert resolve_redirect(db, "inc-000020") == "inc-000010"

    queue = list_review_queue(db)
    assert queue["items"][0]["audit"]["candidate_ids"] == ["inc-000010"]

    res = review_observation(
        db,
        30,
        action="link",
        reason="Linked to canonical",
        version=queue["items"][0]["version"],
        incident_id="inc-000010",
    )
    assert res["incident_id"] == "inc-000010"


def test_resolve_redirect_recovers_legacy_merged_candidate_without_redirect_row(tmp_path):
    from mbi.adapters.state.incident_workflow import (
        list_review_queue,
        resolve_redirect,
        review_observation,
    )

    db = tmp_path / "db.sqlite"
    SQLiteOperationalStore(db).initialize()
    with sqlite3.connect(db) as c:
        # Canonical incident exists; observation 72641 was previously repointed to inc-072585
        # without an incident_redirects row.
        c.execute("INSERT INTO incidents VALUES ('inc-072585','2026-01-01','2026-01-01','[]','[]')")
        c.execute(
            "INSERT INTO observations VALUES (72641,'inc-072585',?,'new_incident',?)",
            (json.dumps({"identifiers": ["Java4Shell"]}), json.dumps({})),
        )
        c.execute(
            "INSERT INTO observations VALUES (72643,NULL,?,'uncertain',?)",
            (
                json.dumps({"identifiers": ["Java4Shell"]}),
                json.dumps({"candidate_ids": ["inc-072641"], "reason_codes": ["unknown_fact_type"]}),
            ),
        )
    c.close()

    assert resolve_redirect(db, "inc-072641") == "inc-072585"
    item = list_review_queue(db)["items"][0]
    assert item["audit"]["candidate_ids"] == ["inc-072585"]
    res = review_observation(
        db,
        72643,
        action="link",
        reason="Linked by operator",
        version=item["version"],
        incident_id="inc-072585",
    )
    assert res["incident_id"] == "inc-072585"


def test_list_review_queue_filters_align_with_audit_reason_codes(tmp_path):
    from mbi.adapters.state.incident_workflow import list_review_queue

    db = tmp_path / "db.sqlite"
    SQLiteOperationalStore(db).initialize()
    with sqlite3.connect(db) as c:
        # Item with non-empty vendors_products yet tagged missing_identity in audit reason_codes
        c.execute(
            "INSERT INTO observations VALUES (101,NULL,?,'uncertain',?)",
            (
                json.dumps({"vendors_products": ["Acme; Server"], "facts": []}),
                json.dumps({"reason_codes": ["missing_identity"], "candidate_ids": []}),
            ),
        )
        # Item tagged unknown_fact_type and no_rule_match
        c.execute(
            "INSERT INTO observations VALUES (102,NULL,?,'uncertain',?)",
            (
                json.dumps({"identifiers": ["CVE-2026-9"], "facts": []}),
                json.dumps({"reason_codes": ["unknown_fact_type", "no_rule_match"], "candidate_ids": []}),
            ),
        )
    c.close()

    mi = list_review_queue(db, reason="missing_identity")
    assert mi["total"] == 1
    assert [it["message_id"] for it in mi["items"]] == [101]
    assert "missing_identity" in mi["items"][0]["reasons"]

    uf = list_review_queue(db, reason="unknown_fact")
    assert uf["total"] == 1
    assert [it["message_id"] for it in uf["items"]] == [102]
    assert "unknown_fact" in uf["items"][0]["reasons"]

    nrm = list_review_queue(db, reason="no_rule_match")
    assert nrm["total"] == 1
    assert [it["message_id"] for it in nrm["items"]] == [102]


def test_raw_messages_persisted_and_returned_in_detail_and_review_queue(tmp_path):
    from datetime import UTC, datetime

    from mbi.adapters.state.incident_management import get_incident_detail
    from mbi.adapters.state.incident_workflow import list_review_queue
    from mbi.domain.models import Message

    db = tmp_path / "db.sqlite"
    store = SQLiteOperationalStore(db)
    store.initialize()

    msg_inc = Message(
        id=201,
        timestamp=datetime(2026, 11, 18, 12, 0, tzinfo=UTC),
        text="Full original raw text for confirmed incident #201",
        url="https://t.me/c/1640733377/201",
        media_type=None,
        reply_to_id=None,
        forwarded_from=None,
    )
    msg_rev = Message(
        id=202,
        timestamp=datetime(2026, 11, 18, 12, 5, tzinfo=UTC),
        text="Full original raw text for review item #202",
        url="https://t.me/c/1640733377/202",
        media_type="photo",
        reply_to_id=201,
        forwarded_from="ThreatFeed",
    )

    with store.transaction() as uow:
        uow.incidents.save_raw_message(msg_inc)
        uow.incidents.save_raw_message(msg_rev)
        uow.commit()

    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO incidents VALUES ('inc-000201','2026-11-18T12:00:00Z','2026-11-18T12:00:00Z','[]','[]')")
        c.execute(
            "INSERT INTO observations VALUES (201,'inc-000201',?,'new_incident',?)",
            (json.dumps({"identifiers": ["CVE-2026-10"]}), json.dumps({"canonical_url": msg_inc.url})),
        )
        c.execute(
            "INSERT INTO observations VALUES (202,NULL,?,'uncertain',?)",
            (json.dumps({"identifiers": []}), json.dumps({"canonical_url": msg_rev.url, "reason_codes": ["missing_identity"]})),
        )
    c.close()

    detail = get_incident_detail(db, "inc-000201")
    assert detail is not None
    assert detail["observations"][0]["raw_text"] == "Full original raw text for confirmed incident #201"

    queue = list_review_queue(db)
    assert queue["items"][0]["raw_text"] == "Full original raw text for review item #202"


def test_review_link_updates_target_incident_identities_facts_and_revisions(tmp_path):
    from mbi.adapters.state.incident_management import get_incident_detail
    from mbi.adapters.state.incident_workflow import list_review_queue, review_observation

    db = tmp_path / "db.sqlite"
    store = SQLiteOperationalStore(db)
    store.initialize()

    with sqlite3.connect(db) as c:
        c.execute(
            "INSERT INTO incidents VALUES ('inc-000300','2026-11-18T10:00:00Z','2026-11-18T10:00:00Z',?,?)",
            (
                json.dumps(["Acme; Portal"]),
                json.dumps([{"type": "vulnerability", "value": "Auth bypass in Portal", "claim_status": "confirmed", "evidence": []}]),
            ),
        )
        c.execute(
            "INSERT INTO observations VALUES (301,NULL,?,'uncertain',?)",
            (
                json.dumps({
                    "identifiers": ["CVE-2026-3001"],
                    "actors": ["UNC9999"],
                    "malware": ["PortalBackdoor"],
                    "vendors_products": ["Acme; Portal"],
                    "matched_rule_ids": ["rce-lpe-vulnerability"],
                    "identity_by_rule": {"rce-lpe-vulnerability": {"identifiers": "CVE-2026-3001"}},
                    "facts": [
                        {"type": "patch", "value": "Fixed in Portal 4.2", "claim_status": "confirmed", "evidence": ["Advisory"]}
                    ],
                }),
                json.dumps({"candidate_ids": ["inc-000300"], "reason_codes": ["below_duplicate_threshold"]}),
            ),
        )
    c.close()

    item = list_review_queue(db)["items"][0]
    review_observation(
        db,
        301,
        action="link",
        reason="Operator confirmed same incident",
        version=item["version"],
        incident_id="inc-000300",
    )

    detail = get_incident_detail(db, "inc-000300")
    assert detail is not None
    assert "CVE-2026-3001" in detail["identity_keys"]
    assert "UNC9999" in detail["identity_keys"]
    assert "PortalBackdoor" in detail["identity_keys"]
    fact_types = {f["type"] for f in detail["current_facts"]}
    assert {"vulnerability", "patch"} <= fact_types
    assert len(detail["revisions"]) == 1
    assert detail["revisions"][0]["source_message_id"] == 301
