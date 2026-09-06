"""Tests for layout migration from legacy MTI/SNI paths to MBI profile layout."""

from __future__ import annotations

import sqlite3
import tarfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from mbi.adapters.state.sqlite_schema import SCHEMA_STATEMENTS, SCHEMA_VERSION
from scripts.migrate_mbi_layout import (
    MigrationError,
    MigrationResult,
    migrate_layout,
)


@dataclass
class LegacyLayout:
    source: Path
    destination: Path
    backup: Path


def _populate_test_sqlite(db_path: Path, checkpoint_id: int, incident_count: int = 3) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        for stmt in SCHEMA_STATEMENTS:
            conn.execute(stmt)
        conn.execute("INSERT INTO schema_metadata(version) VALUES(?)", (SCHEMA_VERSION,))
        conn.execute(
            "INSERT INTO checkpoint(singleton, message_id, updated_at) VALUES(1, ?, ?)",
            (checkpoint_id, "2026-09-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO runs(run_id, payload_json, status, updated_at) VALUES(?, ?, ?, ?)",
            ("run-1", "{}", "completed", "2026-09-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO delivery_outbox(delivery_id, run_id, report_path, summary_json, status, updated_at) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            ("del-1", "run-1", "/path/to/report.md", "{}", "delivered", "2026-09-01T00:00:00Z"),
        )
        for i in range(incident_count):
            inc_id = f"inc-{i}"
            conn.execute(
                "INSERT INTO incidents(incident_id, event_type, first_seen_at, last_seen_at, identity_json, current_facts_json) "
                "VALUES(?, ?, ?, ?, ?, ?)",
                (inc_id, "leak", "2026-09-01T00:00:00Z", "2026-09-01T01:00:00Z", "{}", "[]"),
            )
            conn.execute(
                "INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json) "
                "VALUES(?, ?, ?, ?, ?)",
                (100 + i, inc_id, "{}", "new_incident", "{}"),
            )
        conn.commit()


@pytest.fixture
def layout(tmp_path: Path) -> LegacyLayout:
    source = tmp_path / "legacy"
    destination = tmp_path / "mbi_dest"
    backup = tmp_path / "mbi_backup"

    # Legacy MTI: /var/lib/mti-digest/mti-state.sqlite and /var/lib/mti-digest/reports
    mti_source_db = source / "mti-state.sqlite"
    _populate_test_sqlite(mti_source_db, checkpoint_id=12345, incident_count=4)
    mti_reports = source / "reports"
    mti_reports.mkdir(parents=True, exist_ok=True)
    (mti_reports / "2026-09-01-mti.md").write_text("# MTI Report 1", encoding="utf-8")
    (mti_reports / "2026-09-02-mti.md").write_text("# MTI Report 2", encoding="utf-8")

    # Legacy SNI: /var/lib/mti-digest/sni/mti-state.sqlite and /var/lib/mti-digest/sni/reports
    sni_source_db = source / "sni" / "mti-state.sqlite"
    _populate_test_sqlite(sni_source_db, checkpoint_id=67890, incident_count=2)
    sni_reports = source / "sni" / "reports"
    sni_reports.mkdir(parents=True, exist_ok=True)
    (sni_reports / "2026-09-01-sni.md").write_text("# SNI Report 1", encoding="utf-8")

    return LegacyLayout(source=source, destination=destination, backup=backup)


def _write_conflicting_destination(layout: LegacyLayout) -> None:
    dest_db = layout.destination / "mti-state.sqlite"
    dest_db.parent.mkdir(parents=True, exist_ok=True)
    _populate_test_sqlite(dest_db, checkpoint_id=99999, incident_count=1)


def test_migration_preserves_checkpoint_incidents_runs_and_outbox(layout: LegacyLayout) -> None:
    result = migrate_layout(layout.source, layout.destination, layout.backup)
    assert isinstance(result, MigrationResult)

    mti = result.profile("mti")
    assert mti.checkpoint_after == mti.checkpoint_before == 12345
    assert mti.table_counts_after == mti.table_counts_before
    assert mti.table_counts_after["incidents"] == 4
    assert mti.table_counts_after["runs"] == 1
    assert mti.table_counts_after["delivery_outbox"] == 1
    assert mti.table_counts_after["observations"] == 4
    assert mti.destination_database.is_file()

    sni = result.profile("sni")
    assert sni.checkpoint_after == sni.checkpoint_before == 67890
    assert sni.table_counts_after == sni.table_counts_before
    assert sni.table_counts_after["incidents"] == 2
    assert sni.destination_database.is_file()


def test_migration_refuses_nonmatching_existing_destination(layout: LegacyLayout) -> None:
    _write_conflicting_destination(layout)
    with pytest.raises(MigrationError, match="destination already exists with different digest"):
        migrate_layout(layout.source, layout.destination, layout.backup)


def test_migration_idempotent_when_destination_matches(layout: LegacyLayout) -> None:
    result1 = migrate_layout(layout.source, layout.destination, layout.backup)
    result2 = migrate_layout(layout.source, layout.destination, layout.backup)

    assert result2.profile("mti").digest == result1.profile("mti").digest
    assert result2.profile("sni").digest == result1.profile("sni").digest
    assert result2.profile("mti").checkpoint_after == 12345
    assert result2.profile("sni").checkpoint_after == 67890


def test_migration_copies_reports_intact(layout: LegacyLayout) -> None:
    migrate_layout(layout.source, layout.destination, layout.backup)

    mti_dest_reports = layout.destination / "mti" / "reports"
    assert (mti_dest_reports / "2026-09-01-mti.md").read_text(encoding="utf-8") == "# MTI Report 1"
    assert (mti_dest_reports / "2026-09-02-mti.md").read_text(encoding="utf-8") == "# MTI Report 2"

    sni_dest_reports = layout.destination / "sni" / "reports"
    assert (sni_dest_reports / "2026-09-01-sni.md").read_text(encoding="utf-8") == "# SNI Report 1"


def test_migration_creates_backup_and_preserves_source(layout: LegacyLayout) -> None:
    source_mti_content = (layout.source / "mti-state.sqlite").read_bytes()
    source_sni_content = (layout.source / "sni" / "mti-state.sqlite").read_bytes()

    result = migrate_layout(layout.source, layout.destination, layout.backup)

    assert result.backup_path is not None
    assert result.backup_path.is_file()
    assert tarfile.is_tarfile(result.backup_path)

    # Source files must remain completely unchanged
    assert (layout.source / "mti-state.sqlite").read_bytes() == source_mti_content
    assert (layout.source / "sni" / "mti-state.sqlite").read_bytes() == source_sni_content
