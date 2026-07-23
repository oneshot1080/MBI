"""Durable state and run manifests for the MTI digest pipeline."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

from mti_digest.errors import StateError
from mti_digest.models import RunManifest


@dataclass(frozen=True, slots=True)
class PipelineState:
    """The latest source message included in a committed pipeline run."""

    last_processed_message_id: int
    updated_at: datetime


class StateDurabilityError(StateError):
    """A state replacement succeeded but its directory sync did not."""

    checkpoint_may_have_advanced = True


def utc_now() -> datetime:
    """Return the current time with an explicit UTC offset."""

    return datetime.now(UTC)


def _timestamp(value: datetime) -> str:
    """Serialize an aware timestamp using a stable UTC representation."""

    if value.tzinfo is None:
        raise StateError("timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _fsync_parent_directory(path: Path) -> None:
    """Persist a completed rename on POSIX filesystems."""

    if os.name != "posix":
        return
    directory_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _atomic_json_write(
    path: Path,
    payload: dict[str, Any],
    error_message: str,
    post_replace_error: type[StateError] = StateError,
) -> None:
    """Durably replace *path* with compact UTF-8 JSON from its own directory."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, delete=False
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                json.dump(payload, temporary_file, ensure_ascii=False, separators=(",", ":"))
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, path)
            temporary_path = None
        except (OSError, TypeError, ValueError) as error:
            raise StateError(error_message) from error
        try:
            _fsync_parent_directory(path)
        except OSError as error:
            raise post_replace_error(
                f"{error_message}; durability is uncertain"
            ) from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


class StateStore:
    """Read and atomically update pipeline checkpoints and run manifests."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.state_path = state_dir / "state.json"
        self.manifest_dir = state_dir / "manifests"

    def load(self) -> PipelineState | None:
        """Load the checkpoint, returning ``None`` before initialisation."""

        if not self.state_path.exists():
            return None
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
            message_id = payload["last_processed_message_id"]
            updated_at = datetime.fromisoformat(payload["updated_at"])
            if (
                not isinstance(message_id, int)
                or isinstance(message_id, bool)
                or updated_at.tzinfo is None
            ):
                raise ValueError("invalid state fields")
            return PipelineState(message_id, updated_at.astimezone(UTC))
        except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
            raise StateError("invalid state") from error

    def load_required(self) -> PipelineState:
        """Load a checkpoint or report that the store was not bootstrapped."""

        state = self.load()
        if state is None:
            raise StateError("state is not initialized")
        return state

    def bootstrap(self, latest_id: int) -> PipelineState:
        """Create the initial checkpoint exactly once."""

        self.state_dir.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(self.state_dir / ".bootstrap.lock", timeout=0):
                if self.state_path.exists():
                    raise StateError("state already initialized")
                return self._write_state(PipelineState(latest_id, utc_now()))
        except Timeout as error:
            raise StateError("state bootstrap already in progress") from error

    def commit(self, last_processed_message_id: int) -> PipelineState:
        """Atomically advance the checkpoint without allowing regression."""

        current = self.load_required()
        if last_processed_message_id < current.last_processed_message_id:
            raise StateError("checkpoint cannot move backwards")
        return self._write_state(PipelineState(last_processed_message_id, utc_now()))

    def rebase(self, last_processed_message_id: int) -> PipelineState:
        """Atomically replace a known-invalid checkpoint after operator recovery."""
        if last_processed_message_id < 0:
            raise StateError("checkpoint must be non-negative")
        self.load_required()
        return self._write_state(PipelineState(last_processed_message_id, utc_now()))

    def write_manifest(self, manifest: RunManifest) -> None:
        """Atomically write the current lifecycle record for one pipeline run."""

        run_id_path = Path(manifest.run_id)
        if run_id_path.name != manifest.run_id or manifest.run_id in {"", ".", ".."}:
            raise StateError("invalid manifest run id")
        _atomic_json_write(
            self.manifest_dir / f"{manifest.run_id}.json",
            {
                "run_id": manifest.run_id,
                "started_at": _timestamp(manifest.started_at),
                "completed_at": (
                    _timestamp(manifest.completed_at)
                    if manifest.completed_at is not None
                    else None
                ),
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

    def _write_state(self, state: PipelineState) -> PipelineState:
        _atomic_json_write(
            self.state_path,
            {
                "last_processed_message_id": state.last_processed_message_id,
                "updated_at": _timestamp(state.updated_at),
            },
            "atomic state commit failed",
            StateDurabilityError,
        )
        return state


class RunLock:
    """Reject concurrent executions using a cross-platform file lock."""

    def __init__(self, lock_path: Path) -> None:
        self._lock = FileLock(lock_path, timeout=0)

    def __enter__(self) -> RunLock:
        try:
            self._lock.acquire()
        except Timeout as error:
            raise StateError("pipeline is already running") from error
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        self._lock.release()
