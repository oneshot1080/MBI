"""Contract tests for the transactional SQLite operational store."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType

import pytest

from mbi.adapters.state import sqlite_store as sqlite_store_module
from mbi.adapters.state.sqlite_schema import SCHEMA_STATEMENTS, SCHEMA_VERSION
from mbi.adapters.state.sqlite_store import SQLiteOperationalStore, read_checkpoint_message_id
from mbi.application.incident_ports import (
    DeliveryOutboxRepository,
    IncidentRepository,
    OperationalStore,
    OperationalUnitOfWork,
    RunRepository,
    TransactionCheckpointRepository,
)
from mbi.domain.incidents import (
    DeliveryOutboxItem,
    Incident,
    IncidentRevision,
    Observation,
    ObservationFact,
    ObservationFeatures,
)
from mbi.domain.models import Checkpoint, RunManifest, RunTelemetry
from mbi.errors import StateError
from ui._lib.incident_feed import _query_observation_features


def _now() -> datetime:
    return datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


def _manifest(run_id: str) -> RunManifest:
    return RunManifest(
        run_id=run_id,
        started_at=_now(),
        completed_at=None,
        rules_hash="rules-hash",
        message_count=3,
        telemetry=RunTelemetry(
            codex_invocations=1,
            analysis_attempts=2,
            prompt_bytes=100,
            input_bytes=200,
            rules_bytes=300,
            schema_bytes=400,
            bytes_out=50,
            gatekeeper_evaluated=7,
            gatekeeper_filtered=4,
            gatekeeper_hard_passed=2,
            duration_ms=600,
        ),
    )


def _incident(incident_id: str) -> Incident:
    return Incident(
        incident_id=incident_id,
        first_seen_at=_now(),
        last_seen_at=_now(),
        identity_keys=("example.com", "198.51.100.7"),
        current_facts=(
            ObservationFact(type="target", value="acme", claim_status="claimed", evidence=("m1",)),
        ),
    )


def _features(identifiers: tuple[str, ...] = ("example.com",)) -> ObservationFeatures:
    return ObservationFeatures(
        message_id=1,
        identifiers=identifiers,
        actors=(),
        malware=(),
        victims=(),
        vendors_products=(),
        event_time=_now(),
        facts=(),
        impact=(),
        exploitation=(),
        source_role="primary",
        confidence=0.9,
    )


def test_rule_candidates_require_all_mapped_identity_values(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "state.sqlite")
    store.initialize()
    incident = _incident("inc-rule")
    with store.transaction() as uow:
        uow.incidents.create(incident)
        uow.incidents.upsert_rule_state(
            "inc-rule", "rule-a", _now(), _now(),
            {"identifiers": "example.com", "actors": "198.51.100.7"},
        )
        uow.commit()
    features = replace(_features(), matched_rule_ids=("rule-a",), identity_by_rule={
        "rule-a": {"identifiers": "example.com", "actors": "198.51.100.7"},
    })
    fields = ("identifiers", "actors")
    assert store.incidents.candidates(features, _now(), "rule-a", identity_fields=fields) == (incident,)
    mismatch = replace(features, identity_by_rule={
        "rule-a": {"identifiers": "example.com", "actors": "203.0.113.9"},
    })
    assert store.incidents.candidates(mismatch, _now(), "rule-a", identity_fields=fields) == ()


def test_rule_candidates_match_identity_field_and_value_pairs_not_values_only(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "state.sqlite")
    store.initialize()
    incident = _incident("inc-swapped")
    with store.transaction() as uow:
        uow.incidents.create(incident)
        uow.incidents.upsert_rule_state(
            incident.incident_id, "rule-a", _now(), _now(),
            {"service": "example.com", "issue": "198.51.100.7"},
        )
        uow.commit()
    matching = replace(_features(), identity_by_rule={
        "rule-a": {"service": "example.com", "issue": "198.51.100.7"},
    })
    swapped = replace(_features(), identity_by_rule={
        "rule-a": {"service": "198.51.100.7", "issue": "example.com"},
    })
    fields = ("service", "issue")
    matching = replace(matching, identity_by_rule={
        "rule-a": {"service": "example.com", "issue": "198.51.100.7", "metadata": "changed"},
    })
    assert store.incidents.candidates(matching, _now(), "rule-a", identity_fields=fields) == (incident,)
    assert store.incidents.candidates(swapped, _now(), "rule-a", identity_fields=fields) == ()


def _observation(message_id: int) -> Observation:
    return Observation(
        message_id=message_id,
        canonical_url="https://example.com/post",
        content_hash=f"hash-{message_id}",
        features=_features(),
    )


def _create_v1_store(path: Path) -> None:
    """Create the released v1 schema that still carried incident event_type."""
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE schema_metadata(version INTEGER NOT NULL);
            CREATE TABLE runs(
                run_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE incidents(
                incident_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                identity_json TEXT NOT NULL,
                current_facts_json TEXT NOT NULL
            );
            CREATE TABLE observations(
                message_id INTEGER PRIMARY KEY,
                incident_id TEXT,
                features_json TEXT NOT NULL,
                decision TEXT NOT NULL,
                audit_json TEXT NOT NULL,
                FOREIGN KEY(incident_id) REFERENCES incidents(incident_id)
            );
            CREATE TABLE incident_revisions(
                revision_id TEXT PRIMARY KEY,
                incident_id TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                material_facts_json TEXT NOT NULL,
                source_message_id INTEGER NOT NULL,
                FOREIGN KEY(incident_id) REFERENCES incidents(incident_id)
            );
            CREATE TABLE incident_sources(
                incident_id TEXT NOT NULL,
                message_id INTEGER NOT NULL,
                canonical_url TEXT,
                source_role TEXT NOT NULL,
                PRIMARY KEY(incident_id, message_id)
            );
            CREATE INDEX incident_event_time ON incidents(event_type, last_seen_at);
            INSERT INTO schema_metadata(version) VALUES (1);
            INSERT INTO incidents VALUES ('legacy', 'legacy-type', '2026-01-01T00:00:00Z',
                                         '2026-01-01T00:00:00Z', '[]', '[]');
            """
        )


def test_v1_upgrade_keeps_observation_foreign_key_on_current_incidents_table(tmp_path: Path) -> None:
    path = tmp_path / "legacy.sqlite"
    _create_v1_store(path)

    store = SQLiteOperationalStore(path)
    store.initialize()

    with store.transaction() as uow:
        uow.incidents.add_observation("legacy", _observation(42))
        uow.commit()

    with sqlite3.connect(path) as connection:
        observation_key = connection.execute("PRAGMA foreign_key_list(observations)").fetchone()
        revision_key = connection.execute("PRAGMA foreign_key_list(incident_revisions)").fetchone()
    assert observation_key is not None and observation_key[2] == "incidents"
    assert revision_key is not None and revision_key[2] == "incidents"


def test_v3_upgrade_repairs_observation_foreign_key_left_by_released_v1_upgrade(tmp_path: Path) -> None:
    path = tmp_path / "broken-v3.sqlite"
    _create_v1_store(path)
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            DROP INDEX incident_event_time;
            ALTER TABLE incidents RENAME TO incidents_v1;
            CREATE TABLE incidents(
                incident_id TEXT PRIMARY KEY, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
                identity_json TEXT NOT NULL, current_facts_json TEXT NOT NULL
            );
            INSERT INTO incidents SELECT incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json FROM incidents_v1;
            DROP TABLE incidents_v1;
            CREATE TABLE rule_policy_snapshots(policy_hash TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
            CREATE TABLE incident_rule_state(
                incident_id TEXT NOT NULL, rule_id TEXT NOT NULL, first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL, identity_json TEXT NOT NULL DEFAULT '{}',
                PRIMARY KEY(incident_id, rule_id), FOREIGN KEY(incident_id) REFERENCES incidents(incident_id)
            );
            CREATE TABLE observation_rule_decisions(
                message_id INTEGER NOT NULL, rule_id TEXT NOT NULL, incident_id TEXT,
                policy_hash TEXT NOT NULL, decision_kind TEXT NOT NULL, reason_codes_json TEXT NOT NULL,
                PRIMARY KEY(message_id, rule_id), FOREIGN KEY(message_id) REFERENCES observations(message_id),
                FOREIGN KEY(incident_id) REFERENCES incidents(incident_id),
                FOREIGN KEY(policy_hash) REFERENCES rule_policy_snapshots(policy_hash)
            );
            CREATE INDEX incident_last_seen ON incidents(last_seen_at);
            CREATE INDEX incident_rule_last_seen ON incident_rule_state(rule_id, last_seen_at);
            CREATE INDEX observation_incident ON observations(incident_id);
            UPDATE schema_metadata SET version = 3;
            """
        )

    store = SQLiteOperationalStore(path)
    store.initialize()
    with store.transaction() as uow:
        uow.incidents.add_observation("legacy", _observation(43))
        uow.commit()

    with sqlite3.connect(path) as connection:
        observation_key = connection.execute("PRAGMA foreign_key_list(observations)").fetchone()
        revision_key = connection.execute("PRAGMA foreign_key_list(incident_revisions)").fetchone()
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    assert observation_key is not None and observation_key[2] == "incidents"
    assert revision_key is not None and revision_key[2] == "incidents"
    assert violations == []


def test_v4_upgrade_merges_rule_owned_incidents_for_one_observation(tmp_path: Path) -> None:
    path = tmp_path / "rule-owned.sqlite"
    SQLiteOperationalStore(path).initialize()
    with sqlite3.connect(path) as connection:
        connection.executemany(
            "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
            (
                ("inc-200365-transaction", "2026-09-09T10:01:06Z", "2026-09-09T10:01:06Z", '["MB Bank App"]', "[]"),
                ("inc-200365-complaint", "2026-09-09T10:01:06Z", "2026-09-09T10:01:06Z", '["MB Bank App"]', "[]"),
            ),
        )
        connection.execute(
            "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
            (200365, "inc-200365-transaction", "{}", "new_incident", "{}"),
        )
        connection.executemany(
            "INSERT INTO incident_sources VALUES (?, ?, ?, ?)",
            (
                ("inc-200365-transaction", 200365, "https://t.me/c/1/200365", "customer"),
                ("inc-200365-complaint", 200365, "https://t.me/c/1/200365", "customer"),
            ),
        )
        connection.execute("INSERT INTO rule_policy_snapshots VALUES (?, ?)", ("rules", "{}"))
        connection.executemany(
            "INSERT INTO observation_rule_decisions VALUES (?, ?, ?, ?, ?, ?)",
            (
                (200365, "transaction-failure-high", "inc-200365-transaction", "rules", "new_incident", "[]"),
                (200365, "customer-complaint-high", "inc-200365-complaint", "rules", "new_incident", "[]"),
            ),
        )
        connection.executemany(
            "INSERT INTO incident_rule_state VALUES (?, ?, ?, ?, ?)",
            (
                ("inc-200365-transaction", "transaction-failure-high", "2026-09-09T10:01:06Z", "2026-09-09T10:01:06Z", "{}"),
                ("inc-200365-complaint", "customer-complaint-high", "2026-09-09T10:01:06Z", "2026-09-09T10:01:06Z", "{}"),
            ),
        )
        connection.execute("UPDATE schema_metadata SET version = 4")

    SQLiteOperationalStore(path).initialize()

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT incident_id FROM incidents").fetchall() == [("inc-200365-transaction",)]
        assert connection.execute("SELECT incident_id FROM observations WHERE message_id = 200365").fetchone() == ("inc-200365-transaction",)
        assert connection.execute("SELECT incident_id FROM incident_sources").fetchall() == [("inc-200365-transaction",)]
        assert connection.execute("SELECT DISTINCT incident_id FROM observation_rule_decisions").fetchall() == [("inc-200365-transaction",)]
        assert connection.execute("SELECT COUNT(*) FROM incident_rule_state WHERE incident_id = 'inc-200365-transaction'").fetchone() == (2,)


def _outbox(delivery_id: str, run_id: str) -> DeliveryOutboxItem:
    return DeliveryOutboxItem(
        delivery_id=delivery_id,
        run_id=run_id,
        report_path=Path("reports") / f"{delivery_id}.md",
        summary_payload=json.dumps({"title": "digest"}),
    )


def test_unit_of_work_commits_checkpoint_incident_run_and_outbox_atomically(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with store.transaction() as uow:
        uow.checkpoints.put(Checkpoint(42))
        uow.runs.put(_manifest("run-1"))
        uow.incidents.create(_incident("incident-1"))
        uow.outbox.enqueue(_outbox("delivery-1", "run-1"))
        uow.commit()
    assert store.checkpoints.load_required() == Checkpoint(42)
    assert store.incidents.get("incident-1") is not None
    assert store.outbox.get("delivery-1") is not None


def test_unit_of_work_rolls_back_every_capability_on_failure(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with pytest.raises(RuntimeError):
        with store.transaction() as uow:
            uow.checkpoints.put(Checkpoint(42))
            uow.runs.put(_manifest("run-1"))
            uow.incidents.create(_incident("incident-1"))
            uow.outbox.enqueue(_outbox("delivery-1", "run-1"))
            raise RuntimeError("stop")
    assert store.checkpoints.load() is None
    assert store.incidents.get("incident-1") is None
    assert store.outbox.get("delivery-1") is None
    with store.transaction() as uow:
        assert uow.runs.get("run-1") is None


def test_initialize_records_schema_version_one_and_enforces_it(tmp_path: Path) -> None:
    path = tmp_path / "mti-state.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()
    store.initialize()
    connection = sqlite3.connect(path)
    try:
        row = connection.execute("SELECT version FROM schema_metadata").fetchone()
    finally:
        connection.close()
    assert row == (SCHEMA_VERSION,)
    assert SCHEMA_VERSION == 7

    foreign_connection = sqlite3.connect(path)
    try:
        foreign_connection.execute("UPDATE schema_metadata SET version = 999")
        foreign_connection.commit()
    finally:
        foreign_connection.close()

    with pytest.raises(StateError):
        SQLiteOperationalStore(path).initialize()


def test_state_persists_across_connections(tmp_path: Path) -> None:
    path = tmp_path / "mti-state.sqlite"
    first = SQLiteOperationalStore(path)
    first.initialize()
    with first.transaction() as uow:
        uow.checkpoints.put(Checkpoint(7))
        uow.runs.put(_manifest("run-9"))
        uow.commit()

    reopened = SQLiteOperationalStore(path)
    reopened.initialize()
    assert reopened.checkpoints.load_required() == Checkpoint(7)
    with reopened.transaction() as uow:
        assert uow.runs.get("run-9") == _manifest("run-9")


def test_pending_outbox_returns_oldest_pending_first_with_limit(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with store.transaction() as uow:
        for delivery_id in ("delivery-1", "delivery-2", "delivery-3"):
            uow.outbox.enqueue(_outbox(delivery_id, "run-1"))
        uow.outbox.record_error("delivery-2", "send failed", ambiguous=False)
        uow.commit()

    pending = store.outbox.pending(limit=2)
    assert [item.delivery_id for item in pending] == ["delivery-1", "delivery-3"]
    assert all(item.status == "pending" for item in pending)


def test_outbox_records_summary_document_and_error_including_ambiguous_flag(
    tmp_path: Path,
) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with store.transaction() as uow:
        uow.outbox.enqueue(_outbox("delivery-ok", "run-1"))
        uow.outbox.enqueue(_outbox("delivery-failed", "run-1"))
        uow.outbox.enqueue(_outbox("delivery-ambiguous", "run-1"))
        uow.outbox.record_summary("delivery-ok", 101)
        uow.outbox.record_document("delivery-ok", 102)
        uow.outbox.record_error("delivery-failed", "telegram timeout", ambiguous=False)
        uow.outbox.record_error("delivery-ambiguous", "network reset mid-send", ambiguous=True)
        uow.commit()

    delivered = store.outbox.get("delivery-ok")
    assert delivered is not None
    assert delivered.summary_message_id == 101
    assert delivered.document_message_id == 102
    assert delivered.status == "delivered"

    failed = store.outbox.get("delivery-failed")
    assert failed is not None
    assert failed.status == "failed"
    assert failed.last_error == "telegram timeout"

    ambiguous = store.outbox.get("delivery-ambiguous")
    assert ambiguous is not None
    assert ambiguous.status != "failed"
    assert ambiguous.last_error == "network reset mid-send"

    remaining_ids = {item.delivery_id for item in store.outbox.pending(limit=10)}
    assert "delivery-failed" not in remaining_ids
    assert "delivery-ambiguous" not in remaining_ids


def test_incident_candidates_is_empty_for_unknown_identity(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    candidates = store.incidents.candidates(_features(("unknown.example",)), _now())
    assert candidates == ()


def test_candidates_beyond_the_newest_fifty_are_still_matched(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    base = _now()
    with store.transaction() as uow:
        for index in range(55):
            uow.incidents.create(
                Incident(
                    incident_id=f"incident-{index:03d}",
                    first_seen_at=base + timedelta(minutes=index),
                    last_seen_at=base + timedelta(minutes=index),
                    identity_keys=(
                        ("unique.example",) if index < 5 else (f"other-{index}.example",)
                    ),
                    current_facts=(),
                )
            )
        uow.commit()
    candidates = store.incidents.candidates(_features(("unique.example",)), base)
    assert [incident.incident_id for incident in candidates] == [
        "incident-004",
        "incident-003",
        "incident-002",
        "incident-001",
        "incident-000",
    ]


def test_incident_candidates_matches_identity_keys_for_same_event_type(
    tmp_path: Path,
) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with store.transaction() as uow:
        uow.incidents.create(_incident("incident-1"))
        uow.commit()
    candidates = store.incidents.candidates(_features(("example.com", "198.51.100.7")), _now())
    assert [incident.incident_id for incident in candidates] == ["incident-1"]


def test_incident_candidates_matches_when_observation_has_extra_identifiers(
    tmp_path: Path,
) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with store.transaction() as uow:
        uow.incidents.create(_incident("incident-1"))  # has ("example.com", "198.51.100.7")
        uow.commit()
    # Observation has a superset with an extra identifier "new-target.org"
    candidates = store.incidents.candidates(
        _features(("example.com", "198.51.100.7", "new-target.org")), _now()
    )
    assert [incident.incident_id for incident in candidates] == ["incident-1"]



def test_incident_repository_round_trip_create_get_revision_observation(
    tmp_path: Path,
) -> None:
    path = tmp_path / "mti-state.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()
    incident = _incident("incident-1")
    revision = IncidentRevision(
        revision_id="revision-1",
        incident_id="incident-1",
        observed_at=_now(),
        source_message_id=11,
        material_facts=(
            ObservationFact(
                type="impact", value="outage", claim_status="confirmed", evidence=("m2",)
            ),
        ),
    )
    observation = _observation(11)
    with store.transaction() as uow:
        uow.incidents.create(incident)
        uow.incidents.add_revision(revision)
        uow.incidents.add_observation("incident-1", observation)
        uow.commit()

    loaded = store.incidents.get("incident-1")
    assert loaded == incident

    connection = sqlite3.connect(path)
    try:
        revision_row = connection.execute(
            "SELECT revision_id, incident_id, source_message_id FROM incident_revisions"
        ).fetchall()
        observation_rows = connection.execute(
            "SELECT message_id, incident_id FROM observations"
        ).fetchall()
        source_rows = connection.execute(
            "SELECT incident_id, message_id, canonical_url FROM incident_sources"
        ).fetchall()
    finally:
        connection.close()
    assert revision_row == [("revision-1", "incident-1", 11)]
    assert observation_rows == [(11, "incident-1")]
    assert source_rows == [("incident-1", 11, "https://example.com/post")]


def test_observation_round_trip_preserves_immutable_profile_data(tmp_path: Path) -> None:
    path = tmp_path / "mti-state.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()
    observation = Observation(
        message_id=11,
        canonical_url="https://example.com/post",
        content_hash="hash-11",
        features=replace(
            _features(),
            message_id=11,
            profile_data=MappingProxyType({"service": "MB Bank App", "scope": "widespread"}),
        ),
    )

    with store.transaction() as uow:
        uow.incidents.create(_incident("incident-1"))
        uow.incidents.add_observation("incident-1", observation)
        uow.commit()

    connection = sqlite3.connect(path)
    try:
        features = _query_observation_features(connection.cursor(), "incident-1")
    finally:
        connection.close()
    assert features[0]["profile_data"] == {
        "service": "MB Bank App",
        "scope": "widespread",
    }


def test_orphan_observation_is_allowed_without_incident(tmp_path: Path) -> None:
    path = tmp_path / "mti-state.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()
    with store.transaction() as uow:
        uow.incidents.add_observation(None, _observation(5))
        uow.commit()
    connection = sqlite3.connect(path)
    try:
        rows = connection.execute("SELECT message_id, incident_id FROM observations").fetchall()
    finally:
        connection.close()
    assert rows == [(5, None)]


def test_foreign_keys_are_enforced_inside_transactions(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    revision = IncidentRevision(
        revision_id="revision-orphan",
        incident_id="missing",
        observed_at=_now(),
        source_message_id=1,
        material_facts=(),
    )
    with pytest.raises(StateError):
        with store.transaction() as uow:
            uow.incidents.add_revision(revision)
            uow.commit()


def test_explicit_rollback_discards_uncommitted_writes(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with store.transaction() as uow:
        uow.checkpoints.put(Checkpoint(99))
        uow.rollback()
    assert store.checkpoints.load() is None


def test_original_exception_survives_rollback_failure_on_exit(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with pytest.raises(RuntimeError, match="stop"):
        with store.transaction() as uow:
            uow.checkpoints.put(Checkpoint(42))

            def broken_rollback() -> None:
                raise StateError("rollback blew up")

            uow.rollback = broken_rollback  # type: ignore[method-assign]
            raise RuntimeError("stop")
    assert store.checkpoints.load() is None


def test_initialize_failure_leaves_no_partial_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "mti-state.sqlite"
    store = SQLiteOperationalStore(path)
    monkeypatch.setattr(
        sqlite_store_module,
        "SCHEMA_STATEMENTS",
        (*SCHEMA_STATEMENTS[:3], "CREATE TABLE broken("),
    )
    with pytest.raises(StateError):
        store.initialize()
    connection = sqlite3.connect(path)
    try:
        names = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    finally:
        connection.close()
    assert names == set()


def test_unserializable_incident_facts_raise_state_error(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    incident = Incident(
        incident_id="incident-bad",
        first_seen_at=_now(),
        last_seen_at=_now(),
        identity_keys=("example.com",),
        current_facts=(
            ObservationFact(type="target", value=object(), claim_status="claimed", evidence=()),  # type: ignore[arg-type]
        ),
    )
    with pytest.raises(StateError):
        store.incidents.create(incident)


def test_unserializable_run_manifest_values_raise_state_error(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    manifest = RunManifest(
        run_id="run-bad",
        started_at=_now(),
        completed_at=None,
        rules_hash=object(),  # type: ignore[arg-type]
        message_count=1,
    )
    with pytest.raises(StateError):
        with store.transaction() as uow:
            uow.runs.put(manifest)


def test_unserializable_observation_features_raise_state_error(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    features = ObservationFeatures(
        message_id=1,
        identifiers=(object(),),  # type: ignore[arg-type]
        actors=(),
        malware=(),
        victims=(),
        vendors_products=(),
        event_time=None,
        facts=(),
        impact=(),
        exploitation=(),
        source_role="primary",
        confidence=0.9,
    )
    observation = Observation(
        message_id=1,
        canonical_url=None,
        content_hash="hash",
        features=features,
    )
    with pytest.raises(StateError):
        with store.transaction() as uow:
            uow.incidents.add_observation(None, observation)


def test_enqueue_round_trips_populated_delivery_fields(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    item = DeliveryOutboxItem(
        delivery_id="delivery-populated",
        run_id="run-1",
        report_path=Path("reports") / "delivery-populated.md",
        summary_payload=json.dumps({"title": "digest"}),
        summary_message_id=11,
        document_message_id=None,
        status="failed",
        last_error="boom",
    )
    with store.transaction() as uow:
        uow.outbox.enqueue(item)
        uow.commit()
    assert store.outbox.get("delivery-populated") == item


def test_enqueue_normalizes_empty_status_to_pending(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    item = DeliveryOutboxItem(
        delivery_id="delivery-empty-status",
        run_id="run-1",
        report_path=Path("reports") / "delivery.md",
        summary_payload="{}",
        status="",
    )
    with store.transaction() as uow:
        uow.outbox.enqueue(item)
        uow.commit()
    loaded = store.outbox.get("delivery-empty-status")
    assert loaded is not None
    assert loaded.status == "pending"


@pytest.mark.parametrize("limit", [0, -3])
def test_pending_rejects_non_positive_limit(tmp_path: Path, limit: int) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with pytest.raises(StateError):
        store.outbox.pending(limit=limit)


def test_transaction_rejects_double_enter(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    transaction = store.transaction()
    try:
        transaction.__enter__()
        with pytest.raises(StateError):
            transaction.__enter__()
    finally:
        transaction.__exit__(None, None, None)
    assert store.checkpoints.load() is None


def test_concrete_classes_satisfy_operational_protocols(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    assert isinstance(store, OperationalStore)
    assert isinstance(store.checkpoints, TransactionCheckpointRepository)
    assert isinstance(store.incidents, IncidentRepository)
    assert isinstance(store.outbox, DeliveryOutboxRepository)
    store.initialize()
    with store.transaction() as uow:
        assert isinstance(uow, OperationalUnitOfWork)
        assert isinstance(uow.runs, RunRepository)


def test_read_checkpoint_message_id_returns_none_when_file_missing(tmp_path: Path) -> None:
    assert read_checkpoint_message_id(tmp_path / "missing.sqlite") is None


def test_read_checkpoint_message_id_raises_on_corrupt_file(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.sqlite"
    path.write_bytes(b"not a database")
    with pytest.raises((sqlite3.Error, StateError)):
        read_checkpoint_message_id(path)


def test_v5_upgrade_creates_identities_and_vectors_tables(tmp_path: Path) -> None:
    path = tmp_path / "v5-upgrade.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
                     ("inc-100", "2026-09-01T00:00:00Z", "2026-09-01T00:00:00Z", '["CVE-2026-9999", "VendorX"]', "[]"))
        conn.execute("DROP TABLE incident_identities")
        conn.execute("UPDATE schema_metadata SET version = 5")
        conn.commit()

    store.initialize()

    with sqlite3.connect(path) as conn:
        version = conn.execute("SELECT version FROM schema_metadata").fetchone()
        assert version == (SCHEMA_VERSION,)
        rows = conn.execute("SELECT incident_id, identity_key FROM incident_identities ORDER BY identity_key").fetchall()
        assert rows == [("inc-100", "CVE-2026-9999"), ("inc-100", "VendorX")]


def test_candidates_tier2_semantic_fallback(tmp_path: Path) -> None:
    path = tmp_path / "semantic-fallback.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()

    now = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
    incident = Incident(
        incident_id="inc-phish",
        first_seen_at=now,
        last_seen_at=now,
        identity_keys=("CampaignAlpha",),
        current_facts=(
            ObservationFact(type="campaign", value="Spearphishing targeting banking tokens", claim_status="confirmed", evidence=()),
        ),
    )
    store.incidents.create(incident)

    # Query with non-matching deterministic identity, but identical semantic facts
    obs_features = ObservationFeatures(
        message_id=999,
        source_role="test",
        event_time=now,
        identifiers=(),
        actors=(),
        malware=(),
        vendors_products=(),
        victims=(),
        facts=(
            ObservationFact(type="campaign", value="Spearphishing targeting banking tokens", claim_status="confirmed", evidence=()),
        ),
        impact=(),
        exploitation=(),
        confidence=0.9,
    )

    candidates = store.incidents.candidates(obs_features, now)
    assert len(candidates) == 1
    assert candidates[0].incident_id == "inc-phish"


def test_rule_candidates_include_matching_stable_cve_identifiers(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "state.sqlite")
    store.initialize()
    incident = replace(_incident("inc-cve"), identity_keys=("CVE-2026-88771", "Citrix; NetScaler"))
    with store.transaction() as uow:
        uow.incidents.create(incident)
        uow.incidents.upsert_rule_state(
            incident.incident_id, "zero-day", _now(), _now(),
            {"vendors_products": "Citrix; NetScaler"},
        )
        uow.commit()

    features = replace(
        _features(),
        matched_rule_ids=("rce-lpe-vulnerability",),
        identifiers=("CVE-2026-88771",),
        identity_by_rule={"rce-lpe-vulnerability": {"identifiers": "CVE-2026-88771"}},
    )
    candidates = store.incidents.candidates(
        features, _now(), "rce-lpe-vulnerability", identity_fields=("identifiers",)
    )
    assert len(candidates) == 1
    assert candidates[0].incident_id == "inc-cve"


def test_rule_candidates_match_vendor_prefix_placeholder_and_cross_field_malware(
    tmp_path: Path,
) -> None:
    store = SQLiteOperationalStore(tmp_path / "state.sqlite")
    store.initialize()
    incident = replace(
        _incident("inc-072529"),
        identity_keys=("Optimizely; Optimizely", "OPTIMJACK"),
    )
    with store.transaction() as uow:
        uow.incidents.create(incident)
        uow.incidents.upsert_rule_state(
            incident.incident_id,
            "software-supply-chain",
            _now(),
            _now(),
            {"identifiers": "Chưa rõ", "vendors_products": "Optimizely; Optimizely"},
        )
        uow.commit()

    vp_variant = replace(
        _features(),
        identifiers=("OPTIMJACK",),
        vendors_products=("Optimizely; Web Experimentation",),
        matched_rule_ids=("software-supply-chain",),
        identity_by_rule={
            "software-supply-chain": {
                "identifiers": "OPTIMJACK",
                "vendors_products": "Optimizely; Web Experimentation",
            }
        },
    )
    candidates = store.incidents.candidates(
        vp_variant,
        _now(),
        "software-supply-chain",
        identity_fields=("identifiers", "vendors_products"),
    )
    assert [c.incident_id for c in candidates] == ["inc-072529"]

    malware_cross = replace(
        _features(identifiers=()),
        malware=("OPTIMJACK",),
        matched_rule_ids=("new-malware-analysis",),
        identity_by_rule={"new-malware-analysis": {"malware": "OPTIMJACK"}},
    )
    cross_candidates = store.incidents.candidates(
        malware_cross,
        _now(),
        "new-malware-analysis",
        identity_fields=("malware",),
    )
    assert [c.incident_id for c in cross_candidates] == ["inc-072529"]


def test_upsert_rule_state_preserves_specific_malware_over_generic_term(
    tmp_path: Path,
) -> None:
    store = SQLiteOperationalStore(tmp_path / "state.sqlite")
    store.initialize()
    incident = replace(_incident("inc-072529"), identity_keys=("Optimizely; Optimizely", "OPTIMJACK"))
    with store.transaction() as uow:
        uow.incidents.create(incident)
        uow.incidents.upsert_rule_state(
            incident.incident_id,
            "new-malware-analysis",
            _now(),
            _now(),
            {"malware": "OPTIMJACK"},
        )
        uow.incidents.upsert_rule_state(
            incident.incident_id,
            "new-malware-analysis",
            _now(),
            _now() + timedelta(hours=1),
            {"malware": "cryptocurrency clippers"},
        )
        uow.commit()

    with sqlite3.connect(tmp_path / "state.sqlite") as conn:
        row = conn.execute(
            "SELECT identity_json FROM incident_rule_state WHERE incident_id = ? AND rule_id = ?",
            ("inc-072529", "new-malware-analysis"),
        ).fetchone()
    assert row is not None
    assert json.loads(row[0])["malware"] == "OPTIMJACK"


def test_active_context_digest_formats_recent_incidents(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "state.sqlite")
    store.initialize()
    assert store.incidents.active_context_digest() == ""

    recent = Incident(
        incident_id="inc-072529",
        first_seen_at=_now() - timedelta(days=1),
        last_seen_at=_now(),
        identity_keys=("Optimizely; Optimizely", "OPTIMJACK"),
        current_facts=(
            ObservationFact(type="impact", value="Cryptocurrency clipper injected into JS snippet", claim_status="confirmed", evidence=("m1",)),
        ),
    )
    stale = Incident(
        incident_id="inc-stale",
        first_seen_at=_now() - timedelta(days=30),
        last_seen_at=_now() - timedelta(days=20),
        identity_keys=("OldVendor; OldProduct",),
        current_facts=(
            ObservationFact(type="impact", value="Old incident", claim_status="confirmed", evidence=("m0",)),
        ),
    )
    with store.transaction() as uow:
        uow.incidents.create(recent)
        uow.incidents.create(stale)
        uow.incidents.upsert_rule_state(
            recent.incident_id,
            "software-supply-chain",
            recent.first_seen_at,
            recent.last_seen_at,
            {"vendors_products": "Optimizely; Optimizely"},
        )
        uow.commit()

    digest = store.incidents.active_context_digest(limit=40, lookback_days=14)
    assert "Active Incident Knowledge Base" in digest
    assert "[inc-072529]" in digest
    assert "software-supply-chain" in digest
    assert "Optimizely; Optimizely" in digest
    assert "OPTIMJACK" in digest
    assert "Cryptocurrency clipper injected into JS snippet" in digest
    assert "inc-stale" not in digest

    # Append-only KV-cache stability: adding a newer incident appends at the bottom,
    # keeping earlier lines identical in order and date-level granularity.
    newer = Incident(
        incident_id="inc-newer",
        first_seen_at=_now() - timedelta(hours=2),
        last_seen_at=_now() + timedelta(minutes=5),
        identity_keys=("CVE-2026-9999",),
        current_facts=(
            ObservationFact(type="impact", value="RCE", claim_status="confirmed", evidence=("m2",)),
        ),
    )
    with store.transaction() as uow:
        uow.incidents.create(newer)
        uow.commit()
    digest_after = store.incidents.active_context_digest(limit=40, lookback_days=14)
    assert digest_after.startswith(digest)
    assert digest_after.index("[inc-072529]") < digest_after.index("[inc-newer]")


def test_upsert_rule_state_merges_fields_and_does_not_regress_specific_identity_to_placeholder(
    tmp_path: Path,
) -> None:
    store = SQLiteOperationalStore(tmp_path / "state.sqlite")
    store.initialize()
    inc = Incident(
        incident_id="inc-merge-rule",
        first_seen_at=_now() - timedelta(hours=2),
        last_seen_at=_now(),
        identity_keys=("CVE-2026-8888", "Fortinet; FortiOS"),
        current_facts=(),
    )
    with store.transaction() as uow:
        uow.incidents.create(inc)
        uow.incidents.upsert_rule_state(
            inc.incident_id,
            "rce-lpe-vulnerability",
            inc.first_seen_at,
            inc.last_seen_at,
            {"identifiers": "CVE-2026-8888", "vendors_products": "Fortinet; FortiOS"},
        )
        # Follow-up observation has placeholder identifier and adds actor
        uow.incidents.upsert_rule_state(
            inc.incident_id,
            "rce-lpe-vulnerability",
            inc.first_seen_at,
            inc.last_seen_at,
            {"identifiers": "Chưa rõ", "actors": "UNC1234"},
        )
        uow.commit()

    with sqlite3.connect(tmp_path / "state.sqlite") as conn:
        row = conn.execute(
            "SELECT identity_json FROM incident_rule_state WHERE incident_id = ? AND rule_id = ?",
            (inc.incident_id, "rce-lpe-vulnerability"),
        ).fetchone()
    assert row is not None
    stored = json.loads(row[0])
    assert stored["identifiers"] == "CVE-2026-8888"
    assert stored["vendors_products"] == "Fortinet; FortiOS"
    assert stored["actors"] == "UNC1234"


def test_tiered_identity_key_groups_retrieve_release_cycle_and_specific_victims(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "state.sqlite")
    store.initialize()
    bulletin = _incident("inc-pt-nov")
    intrusion = Incident(
        incident_id="inc-vcb",
        first_seen_at=_now() - timedelta(days=1),
        last_seen_at=_now(),
        identity_keys=("Vietcombank",),
        current_facts=(),
    )
    with store.transaction() as uow:
        uow.incidents.create(bulletin)
        uow.incidents.upsert_rule_state(
            bulletin.incident_id, "vendor-bulletin", _now(), _now(),
            {"release_cycle": "microsoft:patch-tuesday:2026-11"},
        )
        uow.incidents.create(intrusion)
        uow.incidents.upsert_rule_state(
            intrusion.incident_id, "cyber-intrusion", intrusion.first_seen_at, intrusion.last_seen_at,
            {"victims": "Vietcombank"},
        )
        uow.commit()

    rc_obs = replace(_features(), identity_by_rule={
        "vendor-bulletin": {"release_cycle": "microsoft:patch-tuesday:2026-11"}
    })
    assert store.incidents.candidates(
        rc_obs, _now(), "vendor-bulletin",
        identity_key_groups=(("advisory_id", "vendor"), ("release_cycle",)),
    ) == (bulletin,)

    vcb_obs = replace(_features(), victims=("Vietcombank",))
    assert store.incidents.candidates(
        vcb_obs, _now(), "cyber-intrusion",
        identity_key_groups=(("victims",), ("actors", "vendors_products")),
    ) == (intrusion,)

    broad_obs = replace(_features(), victims=("ngân hàng",))
    assert store.incidents.candidates(
        broad_obs, _now(), "cyber-intrusion",
        identity_key_groups=(("victims",), ("actors", "vendors_products")),
    ) == ()



