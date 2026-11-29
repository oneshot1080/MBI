"""Contract tests for the validated filesystem-to-SQLite state migration."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from filelock import FileLock

from mbi.adapters.state import sqlite_migration
from mbi.adapters.state.sqlite_migration import backfill_rule_state, migrate_filesystem_state
from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
from mbi.domain.models import Checkpoint
from mbi.errors import StateError


def _manifest_payload(run_id: str) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "started_at": "2026-01-15T12:00:00Z",
        "completed_at": None,
        "rules_hash": "rules-hash",
        "message_count": 3,
        "status": "committed",
        "message_id_min": 63790,
        "message_id_max": 63792,
        "chunk_count": 1,
        "artifact_id": "artifact-1",
        "delivery_state": "delivered",
        "summary_message_id": 101,
        "document_message_id": 102,
        "error_category": None,
        "error_detail": None,
    }


def _write_legacy_state(
    root: Path,
    *,
    checkpoint: int,
    manifests: tuple[dict[str, Any], ...],
) -> None:
    (root / "manifests").mkdir(parents=True, exist_ok=True)
    (root / "state.json").write_text(
        json.dumps(
            {
                "last_processed_message_id": checkpoint,
                "updated_at": "2026-01-15T12:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    for payload in manifests:
        (root / "manifests" / f"{payload['run_id']}.json").write_text(
            json.dumps(payload),
            encoding="utf-8",
        )


def test_migration_imports_checkpoint_and_manifests_once(tmp_path: Path) -> None:
    _write_legacy_state(tmp_path, checkpoint=63792, manifests=(_manifest_payload("run-1"),))
    result = migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    assert result.checkpoint == 63792
    assert result.manifest_count == 1
    assert result.database_path == tmp_path / "mti-state.sqlite"
    assert len(result.source_hash) == 64
    assert int(result.source_hash, 16) >= 0
    with pytest.raises(StateError, match="already migrated"):
        migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    assert not list(tmp_path.glob("*.migrating"))

    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    assert store.checkpoints.load_required() == Checkpoint(63792)
    with store.transaction() as unit_of_work:
        manifest = unit_of_work.runs.get("run-1")
    assert manifest is not None
    assert manifest.status == "committed"
    assert manifest.message_count == 3


def test_rule_state_backfill_is_idempotent_and_uses_observation_timestamp(tmp_path: Path) -> None:
    path = tmp_path / "mti-state.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()
    connection = __import__("sqlite3").connect(path)
    try:
        connection.execute("INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
                           ("inc-1", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", '["CVE-2026-1"]', "[]"))
        connection.execute("INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
                           (1, "inc-1", json.dumps({"matched_rule_ids": ["breach"], "identity_by_rule": {"breach": {"service": "CVE-2026-1"}}, "event_time": "2026-01-03T00:00:00Z"}), "duplicate_observation", "{}"))
        connection.commit()
    finally:
        connection.close()
    result = backfill_rule_state(path)
    assert result.updated == 1
    assert backfill_rule_state(path).updated == 1
    connection = __import__("sqlite3").connect(path)
    try:
        assert connection.execute("SELECT first_seen_at, last_seen_at FROM incident_rule_state").fetchone() == (
            "2026-01-03T00:00:00Z", "2026-01-03T00:00:00Z"
        )
    finally:
        connection.close()


def test_initialize_invokes_rule_state_backfill(tmp_path: Path) -> None:
    path = tmp_path / "auto-state.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()
    connection = __import__("sqlite3").connect(path)
    try:
        connection.execute("INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
                           ("inc-auto", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", '["CVE-1"]', "[]"))
        connection.execute("INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
                           (2, "inc-auto", json.dumps({"matched_rule_ids": ["rule-auto"], "identity_by_rule": {"rule-auto": {"service": "CVE-1"}}, "event_time": "2026-01-02T00:00:00Z"}), "new_incident", "{}"))
        connection.commit()
    finally:
        connection.close()
    store.initialize()
    connection = __import__("sqlite3").connect(path)
    try:
        assert connection.execute("SELECT rule_id FROM incident_rule_state").fetchone() == ("rule-auto",)
    finally:
        connection.close()


def test_failed_validation_does_not_publish_database(tmp_path: Path) -> None:
    _write_invalid_legacy_manifest(tmp_path)
    with pytest.raises(StateError, match="migration validation failed"):
        migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    assert not (tmp_path / "mti-state.sqlite").exists()
    assert not list(tmp_path.glob("*.migrating"))


def _write_invalid_legacy_manifest(tmp_path: Path) -> None:
    _write_legacy_state(tmp_path, checkpoint=1, manifests=())
    (tmp_path / "manifests" / "broken.json").write_text("{not json", encoding="utf-8")


def test_migration_refuses_an_active_run_lock(tmp_path: Path) -> None:
    _write_legacy_state(tmp_path, checkpoint=10, manifests=())
    with FileLock(tmp_path / "run.lock"):
        with pytest.raises(StateError, match="already running"):
            migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    assert not (tmp_path / "mti-state.sqlite").exists()
    assert not list(tmp_path.glob("*.migrating"))


def test_missing_legacy_checkpoint_is_rejected_with_full_path(tmp_path: Path) -> None:
    with pytest.raises(StateError) as excinfo:
        migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    assert str(tmp_path / "state.json") in str(excinfo.value)
    assert not (tmp_path / "mti-state.sqlite").exists()


@pytest.mark.parametrize(
    "payload",
    [
        "{not json",
        '{"last_processed_message_id": "six"}',
        '{"last_processed_message_id": 63792}',
        '{"last_processed_message_id": true, "updated_at": "2026-01-15T12:00:00Z"}',
    ],
)
def test_invalid_legacy_checkpoint_is_rejected_with_full_path(
    tmp_path: Path,
    payload: str,
) -> None:
    (tmp_path / "state.json").write_text(payload, encoding="utf-8")
    with pytest.raises(StateError) as excinfo:
        migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    assert str(tmp_path / "state.json") in str(excinfo.value)
    assert not (tmp_path / "mti-state.sqlite").exists()


def test_count_or_hash_mismatch_leaves_no_published_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_legacy_state(tmp_path, checkpoint=5, manifests=(_manifest_payload("run-1"),))
    monkeypatch.setattr(sqlite_migration, "_expected_digest", lambda *args: "0" * 64)
    with pytest.raises(StateError, match="migration validation failed"):
        migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    assert not (tmp_path / "mti-state.sqlite").exists()
    assert not list(tmp_path.glob("*.migrating"))


def test_source_hash_is_deterministic_across_sources_and_targets(tmp_path: Path) -> None:
    first_source = tmp_path / "first"
    second_source = tmp_path / "second"
    for source in (first_source, second_source):
        _write_legacy_state(source, checkpoint=777, manifests=(_manifest_payload("run-9"),))

    first = migrate_filesystem_state(first_source, tmp_path / "first.sqlite")
    replay = migrate_filesystem_state(first_source, tmp_path / "replay.sqlite")
    second = migrate_filesystem_state(second_source, tmp_path / "second.sqlite")

    assert first.source_hash == replay.source_hash == second.source_hash


def test_migration_never_mutates_legacy_files(tmp_path: Path) -> None:
    _write_legacy_state(
        tmp_path,
        checkpoint=63792,
        manifests=(_manifest_payload("run-1"), _manifest_payload("run-2")),
    )

    def snapshot() -> dict[str, tuple[bytes, int]]:
        return {
            str(path.relative_to(tmp_path)): (
                path.read_bytes(),
                path.stat().st_mtime_ns,
            )
            for path in sorted(tmp_path.rglob("*"))
            if path.is_file()
        }

    before = snapshot()
    migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    after = snapshot()
    assert {key: after[key] for key in before} == before
    assert set(after) - set(before) == {"mti-state.sqlite"}


def test_rule_state_backfill_keeps_excluded_decisions(tmp_path: Path) -> None:
    path = tmp_path / "mti-state.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()
    connection = __import__("sqlite3").connect(path)
    try:
        connection.execute(
            "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
            ("inc-1", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", '["CVE-2026-1"]', "[]"),
        )
        connection.execute(
            "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
            (
                1,
                "inc-1",
                json.dumps(
                    {
                        "matched_rule_ids": ["breach"],
                        "identity_by_rule": {"breach": {"service": "CVE-2026-1"}},
                        "event_time": "2026-01-03T00:00:00Z",
                    }
                ),
                "excluded",
                json.dumps({"policy_hash": "rules-hash"}),
            ),
        )
        connection.execute(
            "INSERT INTO rule_policy_snapshots(policy_hash, payload_json) VALUES (?, ?)",
            ("rules-hash", json.dumps({"rules_hash": "rules-hash"})),
        )
        connection.execute(
            "INSERT INTO runs(run_id, payload_json, status, updated_at) VALUES (?, ?, ?, ?)",
            ("run-1", json.dumps({"rules_hash": "rules-hash"}), "committed", "2026-01-03T00:00:00Z"),
        )
        connection.commit()
    finally:
        connection.close()

    backfill_rule_state(path)

    connection = __import__("sqlite3").connect(path)
    try:
        kinds = [
            row[0]
            for row in connection.execute(
                "SELECT decision_kind FROM observation_rule_decisions WHERE message_id = 1"
            ).fetchall()
        ]
    finally:
        connection.close()
    assert kinds == ["excluded"]
