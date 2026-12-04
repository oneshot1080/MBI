import json
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_reports_one_snapshot_for_running_job(tmp_path: Path) -> None:
    database = tmp_path / "state.sqlite"
    reports = tmp_path / "reports"
    run_dir = reports / ".runs" / "mti-test"
    for index in range(3):
        (run_dir / f"extract-{index:04d}").mkdir(parents=True)
    for index in (0, 1):
        validation = run_dir / f"extract-{index:04d}" / "accounting-validation"
        validation.mkdir()
        (validation / "validated-chunks.txt").write_text("ok\n")

    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE runs (run_id TEXT, payload_json TEXT, status TEXT, updated_at TEXT)"
        )
        connection.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?)",
            (
                "mti-test",
                json.dumps({"run_id": "mti-test", "status": "started", "message_count": 42}),
                "started",
                "2026-09-07T10:00:00Z",
            ),
        )
        connection.commit()

    completed = subprocess.run(
        [
            sys.executable,
            "scripts/ops/check_job_progress.py",
            "--profile",
            "sni",
            "--state-db",
            str(database),
            "--report-dir",
            str(reports),
            "--batch-size",
            "20",
            "--skip-systemd",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    snapshot = json.loads(completed.stdout)
    assert snapshot["run_id"] == "mti-test"
    assert snapshot["status"] == "started"
    assert snapshot["message_count"] == 42
    assert snapshot["total_batches"] == 3
    assert snapshot["started_batches"] == 3
    assert snapshot["classified_batches"] == 2
    assert snapshot["current_batch"] == 3
    assert snapshot["stage"] == "extract"
