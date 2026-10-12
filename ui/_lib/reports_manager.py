"""Typed read models and data access for Reports and Manifests."""

from __future__ import annotations

import datetime
import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ui._lib.config_bundle import (
    resolve_profile_database,
    resolve_profile_reports_dir,
    resolve_state_dir,
)
from ui._lib.redaction import redact_text
from ui._lib.secrets import SECRET_NAMES
from ui._lib.state_browser import list_markdown_files, read_markdown_text


@dataclass(frozen=True, slots=True)
class RunRecord:
    """Audit-safe representation of a single pipeline run manifest."""

    run_id: str
    status: str
    started_at: str
    completed_at: str
    message_count: int
    message_range: str
    delivery_state: str
    delivery_receipt: str
    artifact_id: str | None
    rules_hash: str
    error_category: str | None
    error_detail: str | None
    raw_payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ReportFile:
    """Safe metadata for a persisted report markdown file."""

    filename: str
    size_bytes: int
    modified_at: str
    full_path: Path


def _resolve_database_path(profile_id: str = "mti") -> Path:
    """Resolve SQLite database path for a given profile."""
    resolved = resolve_profile_database(profile_id)
    if resolved is not None:
        return resolved
    state_dir = resolve_state_dir("", os.environ)
    if profile_id != "mti":
        candidate_dbs = [
            state_dir / profile_id / f"{profile_id}-state.sqlite",
            state_dir / f"{profile_id}-state.sqlite",
            state_dir / profile_id / "mti-state.sqlite",
        ]
        return next(
            (p for p in candidate_dbs if p.exists()), state_dir / profile_id / f"{profile_id}-state.sqlite"
        )
    return state_dir / "mti-state.sqlite"


def _resolve_reports_dir(profile_id: str = "mti") -> Path:
    """Resolve reports directory for a given profile."""
    return resolve_profile_reports_dir(profile_id)


def _connect_sqlite_ro(path: Path) -> sqlite3.Connection | None:
    """Safely open SQLite database in read-only mode, with robust immutable fallback."""
    try:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    except Exception:
        pass
    try:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    except Exception:
        pass
    try:
        return sqlite3.connect(str(path.resolve()))
    except Exception:
        return None


def _format_iso_time(raw: str | None) -> str:
    if not raw or raw == "None":
        return "-"
    clean = str(raw).strip()
    return clean[:19].replace("T", " ")


def load_run_records(
    profile_id: str = "mti",
    limit: int = 50,
    database_path: Path | None = None,
) -> list[RunRecord]:
    """Retrieve typed RunRecord items from the SQLite runs table, newest first."""
    db_file = database_path or _resolve_database_path(profile_id)
    if not db_file.exists():
        return []

    conn = _connect_sqlite_ro(db_file)
    if not conn:
        return []

    records: list[RunRecord] = []
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT run_id, status, updated_at, payload_json
            FROM runs
            ORDER BY updated_at DESC, run_id DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cursor.fetchall()
        for row in rows:
            run_id = str(row[0])
            status = str(row[1])
            updated_at = str(row[2])
            raw_payload: dict[str, Any] = {}
            try:
                raw_payload = json.loads(str(row[3]))
            except Exception:
                pass

            started = _format_iso_time(raw_payload.get("started_at") or updated_at)
            completed = _format_iso_time(raw_payload.get("completed_at"))
            msg_count = int(raw_payload.get("message_count", 0))

            min_id = raw_payload.get("message_id_min")
            max_id = raw_payload.get("message_id_max")
            if min_id is not None and max_id is not None:
                msg_range = f"#{min_id} → #{max_id}"
            elif min_id is not None:
                msg_range = f"#{min_id}"
            else:
                msg_range = "-"

            delivery_st = str(raw_payload.get("delivery_state", "none"))
            summary_id = raw_payload.get("summary_message_id")
            doc_id = raw_payload.get("document_message_id")
            if summary_id or doc_id:
                parts = []
                if summary_id:
                    parts.append(f"Msg #{summary_id}")
                if doc_id:
                    parts.append(f"Doc #{doc_id}")
                receipt = ", ".join(parts)
            else:
                receipt = delivery_st if delivery_st != "none" else "-"

            records.append(
                RunRecord(
                    run_id=run_id,
                    status=status,
                    started_at=started,
                    completed_at=completed,
                    message_count=msg_count,
                    message_range=msg_range,
                    delivery_state=delivery_st,
                    delivery_receipt=receipt,
                    artifact_id=raw_payload.get("artifact_id"),
                    rules_hash=str(raw_payload.get("rules_hash", "")[:8]),
                    error_category=raw_payload.get("error_category"),
                    error_detail=raw_payload.get("error_detail"),
                    raw_payload=raw_payload,
                )
            )
    except Exception:
        return []
    finally:
        conn.close()

    return records


def load_report_files(
    profile_id: str = "mti",
    limit: int = 50,
    reports_dir: Path | None = None,
) -> list[ReportFile]:
    """Retrieve markdown report files safely from reports directory, newest first."""
    target_dir = reports_dir or _resolve_reports_dir(profile_id)
    if not target_dir.is_dir():
        return []

    files = list_markdown_files(target_dir, limit=limit)
    report_files: list[ReportFile] = []
    for f in files:
        try:
            st = f.stat()
            mod_time = datetime.datetime.fromtimestamp(
                st.st_mtime, tz=datetime.timezone.utc
            ).strftime("%Y-%m-%d %H:%M:%S")
            report_files.append(
                ReportFile(
                    filename=f.name,
                    size_bytes=st.st_size,
                    modified_at=mod_time,
                    full_path=f,
                )
            )
        except Exception:
            pass

    return report_files


def read_redacted_report(
    report_file: Path,
    reports_root: Path | None = None,
    environ: dict[str, str] | None = None,
) -> str:
    """Safely read and redact a report file."""
    env = environ if environ is not None else dict(os.environ)
    root = reports_root or report_file.parent
    try:
        content = read_markdown_text(root, report_file.name)
    except Exception:
        return "[Error: Unable to read report file safely]"

    secrets_map = {k: env[k] for k in SECRET_NAMES if k in env and env[k]}
    return redact_text(content, secrets_map)
