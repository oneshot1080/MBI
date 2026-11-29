"""Consistent SQLite backups; restoring never overwrites an open database."""

import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _validate(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("backup integrity check failed")
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("backup foreign key check failed")


def backup_database(source: Path, destination: Path, *, profile_id: str) -> dict[str, Any]:
    source, destination = source.resolve(), destination.resolve()
    manifest = destination.with_suffix(destination.suffix + ".json")
    if not source.is_file() or destination.exists() or manifest.exists() or source == destination:
        raise ValueError("backup requires an existing source and a new destination")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
        staged = Path(staging) / "backup.sqlite"
        with closing(
            sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=15)
        ) as original:
            with closing(sqlite3.connect(staged)) as copied:
                original.backup(copied)
                _validate(copied)
                tables = {
                    r[0]
                    for r in copied.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                schema = (
                    copied.execute("SELECT version FROM schema_metadata").fetchone()
                    if "schema_metadata" in tables
                    else None
                )
                checkpoint = (
                    copied.execute("SELECT message_id FROM checkpoint").fetchone()
                    if "checkpoint" in tables
                    else None
                )
        info = {
            "profile_id": profile_id,
            "created_at": datetime.now(UTC).isoformat(),
            "schema": schema[0] if schema else None,
            "checkpoint": checkpoint[0] if checkpoint else None,
            "sha256": hashlib.sha256(staged.read_bytes()).hexdigest(),
        }
        staged.replace(destination)
        manifest.write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def restore_database(backup: Path, destination: Path) -> None:
    """Restore to a new path for verification; offline replacement is a separate operation."""
    manifest = json.loads(backup.with_suffix(backup.suffix + ".json").read_text(encoding="utf-8"))
    if hashlib.sha256(backup.read_bytes()).hexdigest() != manifest["sha256"]:
        raise ValueError("backup hash mismatch")
    if destination.exists():
        raise ValueError(
            "restore destination exists; stop writers and retain the current database before replacement"
        )
    backup_database(backup, destination, profile_id=manifest["profile_id"])
