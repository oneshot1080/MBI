"""Durable filesystem implementation of the application checkpoint port."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from filelock import FileLock, Timeout

from mti_digest.domain.models import Checkpoint, RunManifest
from mti_digest.errors import StateError


@dataclass(frozen=True, slots=True)
class FilesystemState:
    last_processed_message_id: int
    updated_at: datetime


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise StateError("timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _fsync_parent(path: Path) -> None:
    if os.name != "posix":
        return
    directory_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _atomic_json_write(path: Path, payload: dict[str, object], error_message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
                temporary_path = Path(handle.name)
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, path)
            temporary_path = None
        except (OSError, TypeError, ValueError) as error:
            raise StateError(error_message) from error
        try:
            _fsync_parent(path)
        except OSError as error:
            raise StateError(f"{error_message}; durability is uncertain") from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


class FilesystemCheckpointStore:
    """Read and atomically update the existing state and manifest format."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.state_path = state_dir / "state.json"
        self.manifest_dir = state_dir / "manifests"

    def load(self) -> FilesystemState | None:
        if not self.state_path.exists():
            return None
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
            message_id = payload["last_processed_message_id"]
            updated_at = datetime.fromisoformat(payload["updated_at"])
            if not isinstance(message_id, int) or isinstance(message_id, bool) or updated_at.tzinfo is None:
                raise ValueError("invalid state fields")
            return FilesystemState(message_id, updated_at.astimezone(UTC))
        except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
            raise StateError("invalid state") from error

    def load_required(self) -> Checkpoint:
        state = self.load()
        if state is None:
            raise StateError("state is not initialized")
        return Checkpoint(state.last_processed_message_id)

    def bootstrap(self, latest_id: int) -> Checkpoint:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(self.state_dir / ".bootstrap.lock", timeout=0):
                if self.state_path.exists():
                    raise StateError("state already initialized")
                self._write_state(FilesystemState(latest_id, _utc_now()))
                return Checkpoint(latest_id)
        except Timeout as error:
            raise StateError("state bootstrap already in progress") from error

    def commit(self, checkpoint: Checkpoint | int) -> Checkpoint:
        if isinstance(checkpoint, int) and not isinstance(checkpoint, bool):
            checkpoint = Checkpoint(checkpoint)
        if not isinstance(checkpoint, Checkpoint):
            raise StateError("invalid checkpoint")
        current = self.load_required()
        if checkpoint.last_processed_message_id < current.last_processed_message_id:
            raise StateError("checkpoint cannot move backwards")
        self._write_state(FilesystemState(checkpoint.last_processed_message_id, _utc_now()))
        return checkpoint

    def rebase(self, checkpoint: Checkpoint | int) -> Checkpoint:
        if isinstance(checkpoint, int) and not isinstance(checkpoint, bool):
            checkpoint = Checkpoint(checkpoint)
        if not isinstance(checkpoint, Checkpoint):
            raise StateError("invalid checkpoint")
        if checkpoint.last_processed_message_id < 0:
            raise StateError("checkpoint must be non-negative")
        self.load_required()
        self._write_state(FilesystemState(checkpoint.last_processed_message_id, _utc_now()))
        return checkpoint

    def write_manifest(self, manifest: RunManifest) -> None:
        run_id_path = Path(manifest.run_id)
        if run_id_path.name != manifest.run_id or manifest.run_id in {"", ".", ".."}:
            raise StateError("invalid manifest run id")
        _atomic_json_write(
            self.manifest_dir / f"{manifest.run_id}.json",
            {
                "run_id": manifest.run_id,
                "started_at": _timestamp(manifest.started_at),
                "completed_at": _timestamp(manifest.completed_at) if manifest.completed_at else None,
                "rules_hash": manifest.rules_hash,
                "message_count": manifest.message_count,
                "status": manifest.status,
                "message_id_min": manifest.message_id_min,
                "message_id_max": manifest.message_id_max,
                "chunk_count": manifest.chunk_count,
                "artifact_id": manifest.artifact_id,
                "delivery_state": manifest.delivery_state,
                "summary_message_id": manifest.summary_message_id,
                "document_message_id": manifest.document_message_id,
                "error_category": manifest.error_category,
                "error_detail": manifest.error_detail,
            },
            "atomic manifest write failed",
        )

    def _write_state(self, state: FilesystemState) -> None:
        _atomic_json_write(
            self.state_path,
            {"last_processed_message_id": state.last_processed_message_id, "updated_at": _timestamp(state.updated_at)},
            "atomic state commit failed",
        )


class FilesystemRunLock:
    """Exclusive run lock for one durable state directory."""

    def __init__(self, path: Path) -> None:
        self._lock = FileLock(path, timeout=0)

    def __enter__(self) -> None:
        try:
            self._lock.acquire()
        except Timeout as error:
            raise StateError("pipeline is already running") from error
        return None

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        self._lock.release()
