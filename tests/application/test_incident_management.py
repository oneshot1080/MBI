"""Tests for manual incident management operations (merge and split)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
from mbi.adapters.state.incident_management import get_incident_detail, merge_incidents, split_incident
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
