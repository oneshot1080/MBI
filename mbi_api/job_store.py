"""Persistent operational job store and asynchronous task runner for MBI."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_DEFAULT_STATE_DIR = Path(os.environ.get("MBI_ADMIN_STATE_DIR") or (Path(__file__).resolve().parents[1] / "data" / "admin" if os.name == "nt" else "/var/lib/mbi/admin"))


def _resolve_db_path(state_dir: Path | None = None) -> Path:
    target_dir = state_dir or _DEFAULT_STATE_DIR
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        test_file = target_dir / ".write_test"
        test_file.touch()
        test_file.unlink(missing_ok=True)
        return target_dir / "jobs.sqlite"
    except (OSError, PermissionError):
        # Fallback to project root or local cache if system directory is not writable
        local_dir = Path(__file__).resolve().parents[1] / ".state"
        local_dir.mkdir(parents=True, exist_ok=True)
        return local_dir / "jobs.sqlite"


@dataclass(frozen=True, slots=True)
class JobRecord:
    id: str
    profile_id: str
    operation_key: str
    operation_name: str
    status: str  # "pending", "running", "succeeded", "failed"
    started_at: str
    completed_at: str | None = None
    exit_code: int | None = None
    log_output: str = ""
    error_message: str | None = None
    metadata_json: str = "{}"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["metadata"] = self.metadata
        return data

    @property
    def metadata(self) -> dict[str, Any]:
        try:
            value = json.loads(self.metadata_json)
        except Exception:
            return {}
        return value if isinstance(value, dict) else {}


class JobStore:
    """SQLite-backed persistent storage for operation jobs."""

    def __init__(self, db_path: Path | None = None, *, mark_orphans: bool = True) -> None:
        self.db_path = db_path or _resolve_db_path()
        self.initialize(mark_orphans=mark_orphans)

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _relax_permissions(self) -> None:
        for path in (
            self.db_path,
            self.db_path.with_name(f"{self.db_path.name}-wal"),
            self.db_path.with_name(f"{self.db_path.name}-shm"),
        ):
            try:
                path.chmod(0o660)
            except OSError:
                pass

    def initialize(self, *, mark_orphans: bool = True) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._get_connection()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS operation_jobs (
                    id TEXT PRIMARY KEY,
                    profile_id TEXT NOT NULL,
                    operation_key TEXT NOT NULL,
                    operation_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    exit_code INTEGER,
                    log_output TEXT DEFAULT '',
                    error_message TEXT,
                    metadata_json TEXT DEFAULT '{}'
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_profile_started ON operation_jobs (profile_id, started_at DESC)"
            )
            if mark_orphans:
                conn.execute(
                    """UPDATE operation_jobs
                       SET status = 'interrupted', completed_at = ?,
                           error_message = COALESCE(error_message, 'Admin Console restarted before completion')
                       WHERE status IN ('pending', 'running')
                         AND metadata_json NOT LIKE '%"runner"%external-cli%'""",
                    (datetime.now(timezone.utc).isoformat(),),
                )
            conn.commit()
        self._relax_permissions()

    def create_job(
        self,
        profile_id: str,
        operation_key: str,
        operation_name: str,
        metadata: dict[str, Any] | None = None,
    ) -> JobRecord:
        now_str = datetime.now(timezone.utc).isoformat()
        job_id = f"job-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        record = JobRecord(
            id=job_id,
            profile_id=profile_id,
            operation_key=operation_key,
            operation_name=operation_name,
            status="pending",
            started_at=now_str,
            metadata_json=json.dumps(metadata or {}),
        )
        with closing(self._get_connection()) as conn:
            conn.execute(
                """
                INSERT INTO operation_jobs (
                    id, profile_id, operation_key, operation_name, status,
                    started_at, completed_at, exit_code, log_output, error_message, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.profile_id,
                    record.operation_key,
                    record.operation_name,
                    record.status,
                    record.started_at,
                    record.completed_at,
                    record.exit_code,
                    record.log_output,
                    record.error_message,
                    record.metadata_json,
                ),
            )
            conn.commit()
        self._relax_permissions()
        return record

    def update_job_status(
        self,
        job_id: str,
        status: str,
        *,
        exit_code: int | None = None,
        log_output: str | None = None,
        error_message: str | None = None,
    ) -> JobRecord | None:
        completed_at = (
            datetime.now(timezone.utc).isoformat() if status in ("succeeded", "failed") else None
        )
        with closing(self._get_connection()) as conn:
            current = self.get_job(job_id)
            if not current:
                return None

            new_logs = log_output if log_output is not None else current.log_output
            new_err = error_message if error_message is not None else current.error_message
            new_exit = exit_code if exit_code is not None else current.exit_code

            conn.execute(
                """
                UPDATE operation_jobs
                SET status = ?, completed_at = COALESCE(?, completed_at), exit_code = ?, log_output = ?, error_message = ?
                WHERE id = ?
                """,
                (status, completed_at, new_exit, new_logs, new_err, job_id),
            )
            conn.commit()
        self._relax_permissions()
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> JobRecord | None:
        with closing(self._get_connection()) as conn:
            row = conn.execute("SELECT * FROM operation_jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                return None
            return JobRecord(
                id=row["id"],
                profile_id=row["profile_id"],
                operation_key=row["operation_key"],
                operation_name=row["operation_name"],
                status=row["status"],
                started_at=row["started_at"],
                completed_at=row["completed_at"],
                exit_code=row["exit_code"],
                log_output=row["log_output"] or "",
                error_message=row["error_message"],
                metadata_json=row["metadata_json"] or "{}",
            )

    def list_jobs(self, limit: int = 50, profile_id: str | None = None) -> list[JobRecord]:
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            limit = 50
        limit = max(1, min(limit, 100))
        with closing(self._get_connection()) as conn:
            if profile_id:
                rows = conn.execute(
                    "SELECT * FROM operation_jobs WHERE profile_id = ? ORDER BY started_at DESC LIMIT ?",
                    (profile_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM operation_jobs ORDER BY started_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()

            return [
                JobRecord(
                    id=row["id"],
                    profile_id=row["profile_id"],
                    operation_key=row["operation_key"],
                    operation_name=row["operation_name"],
                    status=row["status"],
                    started_at=row["started_at"],
                    completed_at=row["completed_at"],
                    exit_code=row["exit_code"],
                    log_output=row["log_output"] or "",
                    error_message=row["error_message"],
                    metadata_json=row["metadata_json"] or "{}",
                )
                for row in rows
            ]


class JobRunner:
    """Async background task scheduler and executor for long-running operations."""

    def __init__(self, store: JobStore | None = None) -> None:
        self.store = store or JobStore()
        self._executor = ThreadPoolExecutor(max_workers=4)
        self._tasks: set[asyncio.Task[None]] = set()
        self._closing = False

    async def submit_job(
        self,
        profile_id: str,
        operation_key: str,
        operation_name: str,
        task_func: Callable[[], Any],
        metadata: dict[str, Any] | None = None,
    ) -> JobRecord:
        if self._closing:
            raise RuntimeError("job runner is shutting down")
        job = self.store.create_job(profile_id, operation_key, operation_name, metadata)
        task = asyncio.create_task(self._run_job(job.id, task_func))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    async def shutdown(self) -> None:
        self._closing = True
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        await asyncio.to_thread(self._executor.shutdown, wait=True)

    async def _run_job(self, job_id: str, task_func: Callable[[], Any]) -> None:
        self.store.update_job_status(job_id, "running")
        loop = asyncio.get_running_loop()
        try:
            result = await loop.run_in_executor(self._executor, task_func)
            if isinstance(result, dict):
                succeeded = bool(result.get("succeeded", False))
                exit_code = int(result.get("exit_code", 0 if succeeded else 1))
                log_output = str(result.get("output", ""))[:20000]
            else:
                succeeded = getattr(result, "succeeded", True)
                exit_code = 0 if succeeded else 1
                log_output = str(result)[:20000]
            self.store.update_job_status(
                job_id,
                "succeeded" if succeeded else "failed",
                exit_code=exit_code,
                log_output=log_output,
            )
        except Exception as exc:
            self.store.update_job_status(
                job_id,
                "failed",
                exit_code=1,
                error_message=str(exc)[:20000],
                log_output=f"Error executing operation: {exc}"[:20000],
            )


_GLOBAL_JOB_STORE: JobStore | None = None
_GLOBAL_JOB_RUNNER: JobRunner | None = None


def get_job_store() -> JobStore:
    global _GLOBAL_JOB_STORE
    if _GLOBAL_JOB_STORE is None:
        _GLOBAL_JOB_STORE = JobStore()
    return _GLOBAL_JOB_STORE


def get_job_runner() -> JobRunner:
    global _GLOBAL_JOB_RUNNER
    if _GLOBAL_JOB_RUNNER is None:
        _GLOBAL_JOB_RUNNER = JobRunner(get_job_store())
    return _GLOBAL_JOB_RUNNER


async def shutdown_job_runner() -> None:
    global _GLOBAL_JOB_RUNNER
    if _GLOBAL_JOB_RUNNER is not None:
        await _GLOBAL_JOB_RUNNER.shutdown()
        _GLOBAL_JOB_RUNNER = None
