"""Unit tests for reports and manifests manager read models."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from ui._lib.reports_manager import (
    ReportFile,
    RunRecord,
    load_report_files,
    load_run_records,
    read_redacted_report,
)


def test_load_run_records_empty_when_missing(tmp_path: Path) -> None:
    records = load_run_records(database_path=tmp_path / "nonexistent.sqlite")
    assert records == []


def test_load_run_records_success(tmp_path: Path) -> None:
    db_file = tmp_path / "mti-state.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE runs (
            run_id TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    payload = {
        "run_id": "run-001",
        "started_at": "2026-09-05T01:00:00Z",
        "completed_at": "2026-09-05T01:05:00Z",
        "message_count": 5,
        "message_id_min": 100,
        "message_id_max": 105,
        "delivery_state": "committed",
        "summary_message_id": 9999,
        "rules_hash": "abcdef123456",
        "error_category": None,
        "error_detail": None,
    }
    conn.execute(
        "INSERT INTO runs VALUES (?, ?, ?, ?)",
        ("run-001", json.dumps(payload), "committed", "2026-09-05T01:05:00Z"),
    )
    conn.commit()
    conn.close()

    records = load_run_records(database_path=db_file)
    assert len(records) == 1
    rec = records[0]
    assert isinstance(rec, RunRecord)
    assert rec.run_id == "run-001"
    assert rec.status == "committed"
    assert rec.message_count == 5
    assert rec.message_range == "#100 → #105"
    assert rec.delivery_receipt == "Msg #9999"
    assert rec.rules_hash == "abcdef12"


def test_load_report_files(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    f1 = reports_dir / "report1.md"
    f1.write_text("# Report 1", encoding="utf-8")
    f2 = reports_dir / "report2.md"
    f2.write_text("# Report 2", encoding="utf-8")
    not_md = reports_dir / "ignore.json"
    not_md.write_text("{}", encoding="utf-8")

    files = load_report_files(reports_dir=reports_dir)
    assert len(files) == 2
    assert all(isinstance(f, ReportFile) for f in files)
    names = [f.filename for f in files]
    assert "report1.md" in names
    assert "report2.md" in names
    assert "ignore.json" not in names


def test_read_redacted_report(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    rep = reports_dir / "digest.md"
    rep.write_text("Channel is @secret_ch and token is bot123456", encoding="utf-8")

    environ = {
        "MTI_SOURCE_CHANNEL": "@secret_ch",
        "MTI_BOT_TOKEN": "bot123456",
    }
    content = read_redacted_report(rep, reports_root=reports_dir, environ=environ)
    assert "@secret_ch" not in content
    assert "bot123456" not in content
    assert "[redacted]" in content
