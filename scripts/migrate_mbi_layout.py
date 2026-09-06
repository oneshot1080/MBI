"""Idempotent migration of legacy MTI/SNI SQLite state and reports to MBI profile layout."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sqlite3
import sys
import tarfile
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


class MigrationError(Exception):
    """Raised when layout migration fails validation or invariants."""


@dataclass(frozen=True, slots=True)
class ProfileMigrationResult:
    profile_id: str
    source_database: Path
    destination_database: Path
    checkpoint_before: int
    checkpoint_after: int
    table_counts_before: Mapping[str, int]
    table_counts_after: Mapping[str, int]
    digest: str
    reports_copied: int = 0


@dataclass(frozen=True, slots=True)
class MigrationResult:
    profiles: tuple[ProfileMigrationResult, ...]
    backup_path: Path | None = None

    def profile(self, profile_id: str) -> ProfileMigrationResult:
        for p in self.profiles:
            if p.profile_id == profile_id:
                return p
        raise KeyError(f"Profile {profile_id} not found in migration result")


def _compute_database_digest(path: Path) -> str:
    """Compute canonical content digest for schema and all user tables."""
    hasher = hashlib.sha256()
    with closing(sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)) as conn:
        cursor = conn.execute(
            "SELECT name, type, sql FROM sqlite_master WHERE type IN ('table', 'index', 'view') ORDER BY name"
        )
        for row in cursor.fetchall():
            hasher.update(str(row).encode("utf-8"))

        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        tables = [r[0] for r in cursor.fetchall()]
        for table in tables:
            rows = conn.execute(f"SELECT * FROM `{table}` ORDER BY rowid").fetchall()
            for r in rows:
                hasher.update(repr(r).encode("utf-8"))
    return hasher.hexdigest()


def _verify_sqlite_integrity(path: Path) -> None:
    with closing(sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)) as conn:
        cursor = conn.execute("PRAGMA integrity_check")
        rows = cursor.fetchall()
        if not rows or rows[0][0] != "ok":
            raise MigrationError(f"SQLite integrity check failed for {path}: {rows}")


def _get_checkpoint(path: Path) -> int:
    with closing(sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)) as conn:
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='checkpoint'"
        )
        if not cursor.fetchone():
            return 0
        cursor = conn.execute("SELECT message_id FROM checkpoint WHERE singleton = 1")
        row = cursor.fetchone()
        return int(row[0]) if row and row[0] is not None else 0


def _get_table_counts(path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    with closing(sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)) as conn:
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        tables = [r[0] for r in cursor.fetchall()]
        for table in tables:
            cursor = conn.execute(f"SELECT COUNT(*) FROM `{table}`")
            counts[table] = int(cursor.fetchone()[0])
    return counts


def _resolve_source_database(source_root: Path, profile_id: str) -> Path:
    candidates: tuple[Path, ...]
    if profile_id == "mti":
        candidates = (
            source_root / "mti-state.sqlite",
            source_root / "mti" / "mti-state.sqlite",
        )
    elif profile_id == "sni":
        candidates = (
            source_root / "sni" / "mti-state.sqlite",
            source_root / "sni" / "sni-state.sqlite",
            source_root / "sni-state.sqlite",
        )
    else:
        candidates = (
            source_root / profile_id / f"{profile_id}-state.sqlite",
            source_root / f"{profile_id}-state.sqlite",
            source_root / profile_id / "mti-state.sqlite",
        )

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def _resolve_destination_database(destination_root: Path, profile_id: str) -> Path:
    if profile_id == "mti":
        return destination_root / "mti-state.sqlite"
    elif profile_id == "sni":
        return destination_root / "sni" / "sni-state.sqlite"
    else:
        return destination_root / profile_id / f"{profile_id}-state.sqlite"


def _resolve_source_reports(source_root: Path, profile_id: str) -> Path:
    candidates: tuple[Path, ...]
    if profile_id == "mti":
        candidates = (
            source_root / "reports",
            source_root / "mti" / "reports",
        )
    elif profile_id == "sni":
        candidates = (
            source_root / "sni" / "reports",
            source_root / "reports",
        )
    else:
        candidates = (source_root / profile_id / "reports",)

    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def _resolve_destination_reports(destination_root: Path, profile_id: str) -> Path:
    return destination_root / profile_id / "reports"


def _migrate_database(
    source_db: Path,
    dest_db: Path,
    profile_id: str,
) -> tuple[int, int, Mapping[str, int], Mapping[str, int], str]:
    if not source_db.is_file():
        raise MigrationError(f"Source database for profile '{profile_id}' not found: {source_db}")

    _verify_sqlite_integrity(source_db)
    checkpoint_before = _get_checkpoint(source_db)
    table_counts_before = _get_table_counts(source_db)
    source_digest = _compute_database_digest(source_db)

    if dest_db.exists():
        _verify_sqlite_integrity(dest_db)
        dest_digest = _compute_database_digest(dest_db)
        if dest_digest != source_digest:
            raise MigrationError(
                f"destination already exists with different digest for {profile_id}: "
                f"source={source_digest}, dest={dest_digest}"
            )
        checkpoint_after = _get_checkpoint(dest_db)
        table_counts_after = _get_table_counts(dest_db)
        return (
            checkpoint_before,
            checkpoint_after,
            table_counts_before,
            table_counts_after,
            dest_digest,
        )

    dest_db.parent.mkdir(parents=True, exist_ok=True)
    staging_db = dest_db.with_suffix(".migrating")
    if staging_db.exists():
        staging_db.unlink()

    source_uri = f"file:{source_db.resolve()}?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as src_conn:
        with closing(sqlite3.connect(staging_db)) as dst_conn:
            src_conn.backup(dst_conn)

    _verify_sqlite_integrity(staging_db)
    checkpoint_staging = _get_checkpoint(staging_db)
    table_counts_staging = _get_table_counts(staging_db)
    staging_digest = _compute_database_digest(staging_db)

    if checkpoint_staging != checkpoint_before:
        staging_db.unlink(missing_ok=True)
        raise MigrationError(
            f"Checkpoint mismatch during migration of {profile_id}: "
            f"{checkpoint_staging} != {checkpoint_before}"
        )
    if table_counts_staging != table_counts_before:
        staging_db.unlink(missing_ok=True)
        raise MigrationError(
            f"Table counts mismatch during migration of {profile_id}: "
            f"{table_counts_staging} != {table_counts_before}"
        )
    if staging_digest != source_digest:
        staging_db.unlink(missing_ok=True)
        raise MigrationError(
            f"Digest mismatch during migration of {profile_id}: {staging_digest} != {source_digest}"
        )

    os.replace(staging_db, dest_db)

    return (
        checkpoint_before,
        checkpoint_staging,
        table_counts_before,
        table_counts_staging,
        staging_digest,
    )


def _migrate_reports(source_dir: Path, dest_dir: Path) -> int:
    if not source_dir.is_dir():
        return 0

    dest_dir.mkdir(parents=True, exist_ok=True)
    copied = 0

    for src_file in source_dir.rglob("*"):
        if not src_file.is_file() or src_file.name.startswith("."):
            continue

        rel_path = src_file.relative_to(source_dir)
        dst_file = dest_dir / rel_path

        src_hash = hashlib.sha256(src_file.read_bytes()).hexdigest()
        if dst_file.exists():
            dst_hash = hashlib.sha256(dst_file.read_bytes()).hexdigest()
            if dst_hash != src_hash:
                raise MigrationError(
                    f"Destination report {dst_file} exists with different digest than source {src_file}"
                )
            continue

        dst_file.parent.mkdir(parents=True, exist_ok=True)
        staging_file = dst_file.with_name(f".{dst_file.name}.migrating")
        shutil.copy2(src_file, staging_file)
        staged_hash = hashlib.sha256(staging_file.read_bytes()).hexdigest()
        if staged_hash != src_hash:
            staging_file.unlink(missing_ok=True)
            raise MigrationError(f"Staged report hash mismatch for {dst_file}")
        os.replace(staging_file, dst_file)
        copied += 1

    return copied


def migrate_layout(
    source_root: Path | str,
    destination_root: Path | str,
    backup_root: Path | str | None = None,
    profile_ids: Sequence[str] = ("mti", "sni"),
    backup_marker: Path | str | None = None,
) -> MigrationResult:
    """Migrate SQLite databases and reports from legacy paths to MBI profile layout."""
    source_path = Path(source_root).resolve()
    dest_path = Path(destination_root).resolve()

    if not source_path.exists():
        raise MigrationError(f"Source layout directory does not exist: {source_path}")

    backup_file: Path | None = None
    if backup_root is not None:
        backup_dir = Path(backup_root).resolve()
        backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_file = backup_dir / f"mbi-layout-backup-{timestamp}.tar.gz"

        with tarfile.open(backup_file, "w:gz") as tar:
            tar.add(source_path, arcname=source_path.name)

        if backup_marker is not None:
            marker_path = Path(backup_marker).resolve()
            marker_path.parent.mkdir(parents=True, exist_ok=True)
            staging_marker = marker_path.with_suffix(".tmp")
            staging_marker.write_text(f"{backup_file}\n", encoding="utf-8")
            os.replace(staging_marker, marker_path)

    results: list[ProfileMigrationResult] = []

    for profile_id in profile_ids:
        src_db = _resolve_source_database(source_path, profile_id)
        dst_db = _resolve_destination_database(dest_path, profile_id)

        (
            checkpoint_before,
            checkpoint_after,
            table_counts_before,
            table_counts_after,
            digest,
        ) = _migrate_database(src_db, dst_db, profile_id)

        src_reports = _resolve_source_reports(source_path, profile_id)
        dst_reports = _resolve_destination_reports(dest_path, profile_id)
        reports_copied = _migrate_reports(src_reports, dst_reports)

        results.append(
            ProfileMigrationResult(
                profile_id=profile_id,
                source_database=src_db,
                destination_database=dst_db,
                checkpoint_before=checkpoint_before,
                checkpoint_after=checkpoint_after,
                table_counts_before=table_counts_before,
                table_counts_after=table_counts_after,
                digest=digest,
                reports_copied=reports_copied,
            )
        )

    return MigrationResult(profiles=tuple(results), backup_path=backup_file)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Migrate legacy MTI/SNI SQLite state and reports to MBI layout."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=Path("/var/lib/mti-digest"),
        help="Source directory containing legacy state (default: /var/lib/mti-digest)",
    )
    parser.add_argument(
        "--destination",
        type=Path,
        default=Path("/var/lib"),
        help="Destination directory for MBI layout (default: /var/lib)",
    )
    parser.add_argument(
        "--backup",
        type=Path,
        default=Path("/var/backups/mbi"),
        help="Backup destination directory (default: /var/backups/mbi)",
    )
    parser.add_argument(
        "--backup-marker",
        type=Path,
        default=Path("/var/lib/mbi/admin/last-layout-backup"),
        help="File path to record resolved backup path (default: /var/lib/mbi/admin/last-layout-backup)",
    )
    parser.add_argument(
        "--profile",
        action="append",
        dest="profiles",
        help="Specific profile ID(s) to migrate (default: mti and sni)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    profile_ids = tuple(args.profiles) if args.profiles else ("mti", "sni")

    try:
        result = migrate_layout(
            source_root=args.source,
            destination_root=args.destination,
            backup_root=args.backup,
            profile_ids=profile_ids,
            backup_marker=args.backup_marker,
        )
    except MigrationError as err:
        print(f"ERROR: Migration failed: {err}", file=sys.stderr)
        return 1

    print("MBI Layout Migration Completed Successfully:")
    if result.backup_path:
        print(f"  Backup created: {result.backup_path}")
    for p in result.profiles:
        print(f"  Profile '{p.profile_id}':")
        print(f"    Source DB:      {p.source_database}")
        print(f"    Destination DB: {p.destination_database}")
        print(f"    Checkpoint:     {p.checkpoint_before} -> {p.checkpoint_after}")
        print(f"    Digest:         {p.digest[:16]}...")
        print(f"    Reports copied: {p.reports_copied}")
        print(f"    Table counts:   {dict(p.table_counts_after)}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
