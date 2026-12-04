"""Restore one local profile offline, retaining a verified backup of its current state."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import tempfile
import tomllib
import uuid
from contextlib import closing
from pathlib import Path

from filelock import FileLock, Timeout

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mbi.adapters.state.local_backup import backup_database, restore_database  # noqa: E402
from mbi.adapters.state.sqlite_schema import SCHEMA_VERSION  # noqa: E402


def restore_local_state(root: Path, profile_id: str, backup: Path) -> dict[str, str]:
    root = root.resolve()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", profile_id):
        raise ValueError("invalid profile id")
    if profile_id == "admin-jobs":
        target = root / "data/admin/jobs.sqlite"
        lock_dir = target.parent
    else:
        runtime = tomllib.loads(
            (root / "config/profiles" / profile_id / "runtime.toml").read_text(encoding="utf-8")
        )["runtime"]
        target = Path(runtime["database"])
        lock_dir = Path(runtime.get("lock_directory", str(target.parent)))
    target = target.resolve()
    lock_dir = lock_dir.resolve()
    if not target.is_relative_to(root / "data") or not target.is_file():
        raise ValueError("restore target must be an existing database under local data root")
    if not lock_dir.is_relative_to(root / "data"):
        raise ValueError("pipeline lock must be under local data root")
    manifest = json.loads(backup.with_suffix(backup.suffix + ".json").read_text(encoding="utf-8"))
    if (
        manifest["profile_id"] != profile_id
        or (
            profile_id != "admin-jobs"
            and (manifest["schema"] is None or manifest["schema"] > SCHEMA_VERSION)
        )
        or (profile_id == "admin-jobs" and manifest["schema"] is not None)
    ):
        raise ValueError("backup profile/schema mismatch")
    console_lock = root / "data/admin/.console.lock"
    console_lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        with FileLock(console_lock, timeout=0), FileLock(lock_dir / "run.lock", timeout=0):
            with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
                staged = Path(temporary) / "verified.sqlite"
                restore_database(backup, staged)
                previous = (
                    target.parent / "backups" / ("before-restore-" + uuid.uuid4().hex + ".sqlite")
                )
                backup_database(target, previous, profile_id=profile_id)
                # Flush WAL and refuse active SQLite users before replacing the main file.
                with closing(sqlite3.connect(target, timeout=0, isolation_level=None)) as c:
                    mode = c.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
                    if mode.lower() != "delete":
                        raise ValueError("database has active users")
                    c.execute("BEGIN EXCLUSIVE")
                    c.execute("COMMIT")
                staged.replace(target)
                return {"restored": str(target), "previous_backup": str(previous)}
    except (Timeout, sqlite3.OperationalError) as error:
        raise ValueError(
            "Console/pipeline/database is running; stop all writers before restore"
        ) from error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--backup", required=True, type=Path)
    parser.add_argument(
        "--confirm-outbox-replay-risk",
        action="store_true",
        required=True,
        help="acknowledge that restored pending deliveries/checkpoint can cause replay",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            restore_local_state(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file()), args.profile, args.backup),
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
