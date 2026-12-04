"""Print one read-only JSON snapshot of the latest profile job."""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())


def _paths(args: argparse.Namespace) -> tuple[Path, Path, int]:
    config_root = Path(
        os.environ.get("MBI_CONFIG_ROOT", PROJECT_ROOT / "config" / "profiles")
    )
    profile_root = config_root / args.profile
    runtime_path = profile_root / "runtime.toml"
    pipeline_path = profile_root / "pipeline.toml"
    runtime = (
        tomllib.loads(runtime_path.read_text(encoding="utf-8"))
        if runtime_path.exists()
        else {}
    )
    pipeline = (
        tomllib.loads(pipeline_path.read_text(encoding="utf-8"))
        if pipeline_path.exists()
        else {}
    )
    runtime_values = runtime.get("runtime", {})
    pipeline_values = pipeline.get("pipeline", {})
    database = Path(
        args.state_db
        or runtime_values.get("database", f"data/{args.profile}/state.sqlite")
    )
    reports = Path(
        args.report_dir
        or runtime_values.get("report_directory", f"data/{args.profile}/reports")
    )
    batch_size = int(args.batch_size or pipeline_values.get("messages_per_batch", 1))
    if batch_size < 1:
        raise ValueError("batch size must be positive")
    return database, reports, batch_size


def _service_state(profile: str, skip_systemd: bool) -> str:
    import shutil
    if skip_systemd or shutil.which("systemctl") is None:
        return "skipped"
    try:
        completed = subprocess.run(
            ["systemctl", "is-active", f"mbi-{profile}.service"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return completed.stdout.strip() or "unknown"


def _latest_run(database: Path) -> tuple[dict[str, Any], str | None] | None:
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT payload_json, updated_at FROM runs ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
    if row is None:
        return None
    return json.loads(row[0]), row[1]


def _batch_counts(run_dir: Path) -> tuple[int, int]:
    started = sorted(path for path in run_dir.glob("extract-*") if path.is_dir())
    classified = sum(
        (path / "accounting-validation" / "validated-chunks.txt").is_file() for path in started
    )
    return len(started), classified


def _snapshot(args: argparse.Namespace) -> dict[str, object]:
    database, reports, batch_size = _paths(args)
    latest = _latest_run(database)
    service = _service_state(args.profile, args.skip_systemd)
    if latest is None:
        return {
            "profile": args.profile,
            "service": service,
            "run_id": None,
            "status": "idle",
            "stage": "idle",
            "message_count": 0,
            "total_batches": 0,
            "started_batches": 0,
            "classified_batches": 0,
            "current_batch": None,
            "updated_at": None,
        }

    payload, updated_at = latest
    run_id = str(payload.get("run_id", ""))
    run_dir = reports / ".runs" / run_id
    started, classified = _batch_counts(run_dir)
    message_count = int(payload.get("message_count") or 0)
    recorded_total = int(payload.get("chunk_count") or 0)
    total = recorded_total or math.ceil(message_count / batch_size)
    if (run_dir / "synthesize").is_dir():
        stage = "synthesize"
    elif started > classified:
        stage = "extract"
    elif started:
        stage = "synthesize"
    else:
        stage = "fetch"
    if payload.get("status") in {"committed", "delivered"}:
        stage = "completed"
    return {
        "profile": args.profile,
        "service": service,
        "run_id": run_id,
        "status": payload.get("status", "unknown"),
        "stage": stage,
        "message_count": message_count,
        "total_batches": total,
        "started_batches": started,
        "classified_batches": classified,
        "current_batch": started if stage == "extract" else None,
        "updated_at": updated_at,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--state-db")
    parser.add_argument("--report-dir")
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--skip-systemd", action="store_true")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(_snapshot(args), ensure_ascii=False, indent=2))
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        json.JSONDecodeError,
        tomllib.TOMLDecodeError,
    ) as error:
        print(f"job progress snapshot failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
