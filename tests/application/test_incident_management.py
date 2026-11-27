"""Tests for manual incident management operations (merge and split)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from mbi.adapters.state.incident_management import (
    auto_merge_eligible_uncertain,
    compute_eligible_merge_plans,
    get_incident_detail,
    merge_incidents,
    prune_non_security_uncertain_noise,
    split_incident,
)
from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
from mbi.errors import StateError


def test_detail_preserves_historical_explanation_and_unknown_times(tmp_path):
    db = tmp_path / "detail.sqlite"
    _setup_test_db(db)
    with sqlite3.connect(db) as conn:
        audit = {"reason_codes": ["identity_overlap"], "candidate_ids": ["inc-1"], "identity_confidence": 0.99}
        conn.execute("UPDATE observations SET audit_json=? WHERE message_id=101", (json.dumps(audit),))
    detail = get_incident_detail(db, "inc-1")
    obs = detail["observations"][0]
    assert obs["reason_codes"] == ["identity_overlap"]
    assert obs["identity_confidence"] == 0.99
    assert obs["event_time"] is None
    assert obs["published_at"] is None
    assert obs["ingested_at"] is None
    assert "timeline" in detail


def _setup_test_db(db_path: Path) -> None:
    store = SQLiteOperationalStore(db_path)
    store.initialize()

    with sqlite3.connect(db_path) as conn:
        # Create 2 incidents
        conn.execute(
            "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
            ("inc-1", "2026-09-01T10:00:00Z", "2026-09-01T12:00:00Z", '["CVE-2026-0001", "Apache"]',
             json.dumps([{"type": "impact", "value": "RCE"}])),
        )
        conn.execute(
            "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
            ("inc-2", "2026-09-01T09:00:00Z", "2026-09-01T15:00:00Z", '["CVE-2026-0002", "Tomcat"]',
             json.dumps([{"type": "vector", "value": "Network"}])),
        )
        # Observations
        conn.execute(
            "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
            (101, "inc-1", json.dumps({"identifiers": ["CVE-2026-0001"], "facts": [{"type": "impact", "value": "RCE"}]}),
             "new_incident", json.dumps({"canonical_summary": "Obs 101 summary"})),
        )
        conn.execute(
            "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
            (102, "inc-1", json.dumps({"identifiers": ["Apache"], "facts": []}),
             "material_update", json.dumps({"canonical_summary": "Obs 102 summary"})),
        )
        conn.execute(
            "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
            (201, "inc-2", json.dumps({"identifiers": ["CVE-2026-0002"], "facts": [{"type": "vector", "value": "Network"}]}),
             "new_incident", json.dumps({"canonical_summary": "Obs 201 summary"})),
        )
        # Sources
        conn.execute("INSERT INTO incident_sources VALUES (?, ?, ?, ?)", ("inc-1", 101, "https://t.me/c/1/101", "channel"))
        conn.execute("INSERT INTO incident_sources VALUES (?, ?, ?, ?)", ("inc-1", 102, "https://t.me/c/1/102", "channel"))
        conn.execute("INSERT INTO incident_sources VALUES (?, ?, ?, ?)", ("inc-2", 201, "https://t.me/c/1/201", "channel"))
        conn.commit()


def test_merge_incidents_combines_sources_facts_and_repoints_observations(tmp_path: Path) -> None:
    db_path = tmp_path / "test-merge.sqlite"
    _setup_test_db(db_path)

    res = merge_incidents(db_path, canonical_id="inc-1", merge_ids=["inc-2"])
    assert res["status"] == "success"
    assert res["canonical_id"] == "inc-1"
    assert res["first_seen_at"] == "2026-09-01T09:00:00Z"
    assert res["last_seen_at"] == "2026-09-01T15:00:00Z"

    detail = get_incident_detail(db_path, "inc-1")
    assert detail is not None
    assert "CVE-2026-0001" in detail["identity_keys"]
    assert "CVE-2026-0002" in detail["identity_keys"]
    assert len(detail["observations"]) == 3  # 101, 102, 201
    assert len(detail["sources"]) == 3

    # inc-2 should be gone
    assert get_incident_detail(db_path, "inc-2") is None


def test_merge_nonexistent_incident_raises(tmp_path: Path) -> None:
    db_path = tmp_path / "test-missing.sqlite"
    _setup_test_db(db_path)

    with pytest.raises(StateError, match="not found"):
        merge_incidents(db_path, canonical_id="inc-1", merge_ids=["inc-missing"])


def test_split_incident_moves_observations_to_new_incident(tmp_path: Path) -> None:
    db_path = tmp_path / "test-split.sqlite"
    _setup_test_db(db_path)

    res = split_incident(db_path, incident_id="inc-1", observation_ids=[102], new_incident_id="inc-1-split")
    assert res["status"] == "success"
    assert res["original_incident_id"] == "inc-1"
    assert res["new_incident_id"] == "inc-1-split"

    orig = get_incident_detail(db_path, "inc-1")
    assert orig is not None
    assert len(orig["observations"]) == 1
    assert orig["observations"][0]["message_id"] == 101

    new_inc = get_incident_detail(db_path, "inc-1-split")
    assert new_inc is not None
    assert len(new_inc["observations"]) == 1
    assert new_inc["observations"][0]["message_id"] == 102
    assert "Apache" in new_inc["identity_keys"]


def test_split_all_observations_fails(tmp_path: Path) -> None:
    db_path = tmp_path / "test-split-all.sqlite"
    _setup_test_db(db_path)

    with pytest.raises(ValueError, match="cannot split all observations"):
        split_incident(db_path, incident_id="inc-1", observation_ids=[101, 102])


def test_compute_eligible_merge_plans_clusters_campaigns_and_avoids_placeholder_cve(tmp_path: Path) -> None:
    db_path = tmp_path / "test-campaign-merge.sqlite"
    store = SQLiteOperationalStore(db_path)
    store.initialize()

    with sqlite3.connect(db_path) as conn:
        rows = [
            ("inc-sea-1", "2026-11-16T23:00:00Z", "2026-11-16T23:00:00Z", ["KUKURAT", "PerfectPioneer RAT", "Squidoor"]),
            ("inc-sea-2", "2026-11-18T08:00:00Z", "2026-11-18T08:00:00Z", ["KUKURAT", "PerfectPioneer RAT", "TGR-STA-0049"]),
            ("inc-java-1", "2026-11-17T00:00:00Z", "2026-11-18T05:00:00Z", ["CVE-2026-114938", "Java4Shell"]),
            ("inc-java-2", "2026-11-18T11:00:00Z", "2026-11-18T11:00:00Z", ["Java4Shell", "Eclipse; Temurin"]),
            ("inc-ms-1", "2026-11-10T22:00:00Z", "2026-11-10T22:00:00Z", ["CVE-2026-124194", "Microsoft:2026-11"]),
            ("inc-ms-2", "2026-11-10T23:30:00Z", "2026-11-10T23:30:00Z", ["Microsoft:2026-11", "Microsoft; SharePoint Server"]),
            ("inc-ot-1", "2026-11-10T09:00:00Z", "2026-11-10T09:00:00Z", ["Danfoss; refrigeration controllers", "IRGC", "Shahid Kaveh"]),
            ("inc-ot-2", "2026-11-10T16:30:00Z", "2026-11-10T16:30:00Z", ["Danfoss; refrigeration controller", "IRGC"]),
            # Unrelated incidents sharing placeholder CVE-2026-XXXX must stay separate
            ("inc-ph-1", "2026-11-04T12:00:00Z", "2026-11-04T12:00:00Z", ["CVE-2026-XXXX", "Xen; Xen Hypervisor"]),
            ("inc-ph-2", "2026-11-04T12:15:00Z", "2026-11-04T12:15:00Z", ["CVE-2026-XXXX", "Ruby on Rails; Active Storage"]),
        ]
        for idx, (iid, fs, ls, idents) in enumerate(rows, start=1):
            conn.execute(
                "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
                (iid, fs, ls, json.dumps(idents), json.dumps([{"type": "impact", "value": "Test"}])),
            )
            conn.execute(
                "INSERT INTO observations VALUES (?, ?, ?, 'new_incident', '{}')",
                (idx, iid, json.dumps({"identifiers": idents, "facts": []})),
            )
        conn.commit()

    plans = compute_eligible_merge_plans(db_path)
    clusters = {frozenset([p["canonical"], *p["merges"]]) for p in plans}

    assert frozenset({"inc-sea-1", "inc-sea-2"}) in clusters
    assert frozenset({"inc-java-1", "inc-java-2"}) in clusters
    assert frozenset({"inc-ms-1", "inc-ms-2"}) in clusters
    assert frozenset({"inc-ot-1", "inc-ot-2"}) in clusters
    assert all("inc-ph-1" not in c and "inc-ph-2" not in c for c in clusters)


def test_prune_noise_handles_roundups_actors_and_reviewed_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "test-prune-v2.sqlite"
    store = SQLiteOperationalStore(db_path)
    store.initialize()

    with sqlite3.connect(db_path) as conn:
        obs = [
            # Roundup mentioning malware -> prune
            (901, {"malware": ["XMRig"], "facts": [{"type": "roundup_report", "value": "Weekly recap", "evidence": ["XMRig mentioned"]}]}),
            # Regulatory fine mentioning exploit word in evidence -> prune
            (902, {"vendors_products": ["Meta; Facebook"], "facts": [{"type": "regulatory_fine", "value": "GDPR fine", "evidence": ["privacy exploit debate"]}]}),
            # Actor without CVE -> keep
            (903, {"actors": ["The Com/Scattered Spider"], "facts": [{"type": "incident", "value": "Ransomware wave", "evidence": ["extortion"]}]}),
            # Already reviewed row -> skip scanning
            (904, {"vendors_products": ["App"], "facts": [{"type": "telemetry_behavior", "value": "Telemetry", "evidence": ["telemetry"]}]}),
        ]
        for mid, feat in obs:
            conn.execute(
                "INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json) VALUES (?, NULL, ?, 'uncertain', '{}')",
                (mid, json.dumps(feat)),
            )
        conn.execute(
            "INSERT INTO observation_reviews(message_id, action, reason, actor, created_at, version) VALUES (904, 'dismiss', 'legacy', 'admin', '2026-11-18T00:00:00Z', 'v1')"
        )
        conn.commit()

    dry = prune_non_security_uncertain_noise(db_path, execute=False)
    assert dry["total_uncertain_scanned"] == 3
    assert dry["noise_count"] == 2
    assert dry["retained_uncertain_count"] == 1

    res = prune_non_security_uncertain_noise(db_path, execute=True)
    assert res["status"] == "success"
    assert res["pruned_noise_count"] == 2
    with sqlite3.connect(db_path) as conn:
        decisions = dict(conn.execute("SELECT message_id, decision FROM observations ORDER BY message_id").fetchall())
    assert decisions == {901: "excluded", 902: "excluded", 903: "uncertain", 904: "uncertain"}


def test_auto_merge_eligible_uncertain(tmp_path: Path) -> None:
    db_path = tmp_path / "test-automerge.sqlite"
    _setup_test_db(db_path)

    # Insert an uncertain observation with CVE-2026-0001 (matches inc-1)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json)
            VALUES (?, NULL, ?, 'uncertain', ?)
            """,
            (
                301,
                json.dumps({
                    "identifiers": ["CVE-2026-0001"],
                    "vendors_products": ["Apache; HTTP Server"],
                    "facts": [{"type": "impact", "value": "RCE", "evidence": ["CVE-2026-0001 exploited"]}],
                }),
                json.dumps({"canonical_url": "https://t.me/c/1/301"}),
            ),
        )

    # Dry run
    dry = auto_merge_eligible_uncertain(db_path, execute=False, create_backup=False)
    assert dry["status"] == "dry_run"
    assert dry["eligible_merges_count"] == 1
    assert dry["planned_merges"][0]["target_incident"] == "inc-1"

    # Execute
    res = auto_merge_eligible_uncertain(db_path, execute=True, create_backup=False)
    assert res["status"] == "ok"
    assert res["merged_observations_count"] == 1
    assert res["enriched_incidents_count"] == 1

    # Verify state in DB
    with sqlite3.connect(db_path) as conn:
        row = conn.execute("SELECT incident_id, decision FROM observations WHERE message_id = 301").fetchone()
        assert row[0] == "inc-1"
        assert row[1] == "duplicate"


def test_prune_non_security_uncertain_noise(tmp_path: Path) -> None:
    db_path = tmp_path / "test-prune.sqlite"
    _setup_test_db(db_path)

    with sqlite3.connect(db_path) as conn:
        # 1. Security uncertain (has CVE)
        conn.execute(
            """
            INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json)
            VALUES (?, NULL, ?, 'uncertain', ?)
            """,
            (
                401,
                json.dumps({
                    "identifiers": ["CVE-2026-5555"],
                    "facts": [{"type": "vulnerability", "value": "auth bypass", "evidence": ["CVE-2026-5555"]}],
                }),
                json.dumps({"canonical_summary": "Security alert"}),
            ),
        )
        # 2. Non-security noise (no CVE, no exploit, no rules, just marketing/business)
        conn.execute(
            """
            INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json)
            VALUES (?, NULL, ?, 'uncertain', ?)
            """,
            (
                402,
                json.dumps({
                    "identifiers": ["market growth"],
                    "vendors_products": ["Acme Corp"],
                    "facts": [{"type": "business", "value": "market expanded", "evidence": ["earnings rose 10%"]}],
                }),
                json.dumps({"canonical_summary": "Business article"}),
            ),
        )

    # Dry run
    dry = prune_non_security_uncertain_noise(db_path, execute=False)
    assert dry["status"] == "dry_run"
    assert dry["noise_count"] == 1
    assert dry["retained_uncertain_count"] == 1

    # Execute
    exec_res = prune_non_security_uncertain_noise(db_path, execute=True)
    assert exec_res["status"] == "success"
    assert exec_res["pruned_noise_count"] == 1

    # Verify in DB
    with sqlite3.connect(db_path) as conn:
        row_sec = conn.execute("SELECT decision FROM observations WHERE message_id = 401").fetchone()
        row_noise = conn.execute("SELECT decision FROM observations WHERE message_id = 402").fetchone()
        assert row_sec[0] == "uncertain"
        assert row_noise[0] == "excluded"


def test_get_incident_detail_builds_chronological_history_entries(tmp_path: Path) -> None:
    from mbi.adapters.state.alert_tracker import ensure_sent_messages_table

    db_path = tmp_path / "test-history.sqlite"
    store = SQLiteOperationalStore(db_path)
    store.initialize()

    with sqlite3.connect(db_path) as conn:
        ensure_sent_messages_table(conn)
        conn.execute(
            "INSERT INTO incidents(incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json) VALUES (?, ?, ?, ?, ?)",
            (
                "inc-1",
                "2026-11-25T10:00:00Z",
                "2026-11-25T12:00:00Z",
                json.dumps(["CVE-2026-1111"]),
                json.dumps([
                    {"type": "vulnerability", "value": "Initial RCE flaw"},
                    {"type": "remediation", "value": "Vendor released patch 1.2.3"},
                ]),
            ),
        )
        conn.execute(
            "INSERT INTO raw_messages(message_id, canonical_url, raw_text, published_at, ingested_at) VALUES (?, ?, ?, ?, ?)",
            (101, "https://t.me/c/1/101", "Initial telegram post", "2026-11-25T10:00:00Z", "2026-11-25T10:00:05Z"),
        )
        conn.execute(
            "INSERT INTO raw_messages(message_id, canonical_url, raw_text, published_at, ingested_at) VALUES (?, ?, ?, ?, ?)",
            (102, "https://t.me/c/1/102", "Patch released in 1.2.3", "2026-11-25T12:00:00Z", "2026-11-25T12:00:05Z"),
        )
        conn.execute(
            "INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json) VALUES (?, ?, ?, ?, ?)",
            (
                101,
                "inc-1",
                json.dumps({"matched_rule_ids": ["rce-lpe-vulnerability"], "facts": [{"type": "vulnerability", "value": "Initial RCE flaw"}]}),
                "new_incident",
                json.dumps({"canonical_url": "https://t.me/c/1/101", "canonical_summary": "Initial advisory", "published_at": "2026-11-25T10:00:00Z"}),
            ),
        )
        conn.execute(
            "INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json) VALUES (?, ?, ?, ?, ?)",
            (
                102,
                "inc-1",
                json.dumps({"matched_rule_ids": ["rce-lpe-vulnerability"]}),
                "material_update",
                json.dumps({"canonical_url": "https://t.me/c/1/102", "canonical_summary": "Patch advisory", "published_at": "2026-11-25T12:00:00Z"}),
            ),
        )
        conn.execute(
            "INSERT INTO incident_revisions(revision_id, incident_id, observed_at, material_facts_json, source_message_id) VALUES (?, ?, ?, ?, ?)",
            ("inc-1-r102", "inc-1", "2026-11-25T12:00:00Z", json.dumps([{"type": "remediation", "value": "Vendor released patch 1.2.3"}]), 102),
        )
        conn.execute(
            "INSERT INTO incident_sources(incident_id, message_id, canonical_url, source_role) VALUES (?, ?, ?, ?)",
            ("inc-1", 101, "https://t.me/c/1/101", "initial"),
        )
        conn.execute(
            "INSERT INTO incident_sources(incident_id, message_id, canonical_url, source_role) VALUES (?, ?, ?, ?)",
            ("inc-1", 102, "https://t.me/c/1/102", "update"),
        )
        conn.execute(
            "INSERT INTO telegram_sent_messages(chat_id, telegram_message_id, reply_to_message_id, message_kind, incident_id, title, content_html, status, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("-1001", 900, None, "realtime_new", "inc-1", "Initial alert", "<b>Ghi nhận sự kiện mới</b><br/>RCE flaw", "sent", "2026-11-25T10:01:00Z"),
        )
        # Ensure exact incident_id matching (inc-10 operation must NOT appear on inc-1)
        conn.execute(
            "INSERT INTO incident_operations(operation_id, kind, args_json, reason, actor, created_at, before_json, after_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("op-1", "merge", json.dumps({"canonical_id": "inc-1", "merge_ids": ["inc-2"]}), "Gộp tin trùng", "admin", "2026-11-25T13:00:00Z", "{}", "{}"),
        )
        conn.execute(
            "INSERT INTO incident_operations(operation_id, kind, args_json, reason, actor, created_at, before_json, after_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("op-10", "split", json.dumps({"incident_id": "inc-10"}), "Unrelated op", "admin", "2026-11-25T14:00:00Z", "{}", "{}"),
        )
        conn.commit()

    detail = get_incident_detail(db_path, "inc-1")
    assert detail is not None
    entries = detail["history_entries"]
    assert [e["event_type"] for e in entries] == ["initial", "alert_sent", "update", "operation"]
    assert entries[0]["added_facts"] == [{"type": "vulnerability", "value": "Initial RCE flaw"}]
    assert "Ghi nhận sự kiện mới" in entries[1]["summary"]
    assert entries[2]["added_facts"] == [{"type": "remediation", "value": "Vendor released patch 1.2.3"}]
    assert entries[3]["title"] == "Gộp sự cố thủ công"
    assert entries[3]["actor"] == "admin"
    assert len(detail["sent_alerts"]) == 1
    assert len(detail["operations"]) == 1
    assert detail["operations"][0]["operation_id"] == "op-1"

