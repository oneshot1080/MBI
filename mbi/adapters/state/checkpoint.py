"""Filesystem checkpoint repository."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Self

from filelock import FileLock, Timeout

from mbi.adapters.state._atomic import atomic_json_write
from mbi.domain.models import Checkpoint
from mbi.errors import CheckpointNotInitialized, StateError


class StateDurabilityError(StateError):
    """The replacement happened, but directory durability is uncertain."""

    checkpoint_may_have_advanced = True


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise StateError("timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class FilesystemCheckpointRepository:
    """Persist monotonic source positions in the production ``state.json`` format."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.state_path = state_dir / "state.json"
        self._lock_path = state_dir / ".checkpoint.lock"

    def load(self) -> Checkpoint | None:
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
            return Checkpoint(message_id)
        except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
            raise StateError("invalid state") from error

    def load_required(self) -> Checkpoint:
        checkpoint = self.load()
        if checkpoint is None:
            raise CheckpointNotInitialized("state is not initialized")
        return checkpoint

    def bootstrap(self, latest_id: int) -> Checkpoint:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(self.state_dir / ".bootstrap.lock", timeout=0):
                if self.state_path.exists():
                    raise StateError("state already initialized")
                checkpoint = Checkpoint(latest_id)
                self._write(checkpoint)
                return checkpoint
        except Timeout as error:
            raise StateError("state bootstrap already in progress") from error

    def commit(self, checkpoint: Checkpoint) -> Checkpoint:
        with self._exclusive_checkpoint_lock():
            current = self.load_required()
            if checkpoint.last_processed_message_id < current.last_processed_message_id:
                raise StateError("checkpoint cannot move backwards")
            self._write(checkpoint)
            return checkpoint

    def rebase(self, checkpoint: Checkpoint) -> Checkpoint:
        if checkpoint.last_processed_message_id < 0:
            raise StateError("checkpoint must be non-negative")
        with self._exclusive_checkpoint_lock():
            self.load_required()
            self._write(checkpoint)
            return checkpoint

    @contextmanager
    def _exclusive_checkpoint_lock(self) -> Iterator[None]:
        lock = FileLock(self._lock_path, timeout=0)
        try:
            lock.acquire()
        except Timeout as error:
            raise StateError("checkpoint update already in progress") from error
        try:
            yield
        finally:
            lock.release()

    def _write(self, checkpoint: Checkpoint) -> None:
        atomic_json_write(
            self.state_path,
            {
                "last_processed_message_id": checkpoint.last_processed_message_id,
                "updated_at": _timestamp(_utc_now()),
            },
            "atomic state commit failed",
            StateDurabilityError,
        )


class FilesystemRunLock:
    """Exclusive lock used by operator-triggered runs and recovery scripts."""

    def __init__(self, path: Path) -> None:
        self._lock = FileLock(path, timeout=0)

    def __enter__(self) -> Self:
        try:
            self._lock.acquire()
        except Timeout as error:
            raise StateError("pipeline is already running") from error
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._lock.release()
