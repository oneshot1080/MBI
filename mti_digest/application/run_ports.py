"""Contracts used by the run lifecycle coordinator."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ContextManager
from pathlib import Path
from typing import Protocol

from mti_digest.domain.models import Checkpoint, Message
from mti_digest.models import RunManifest


class RunMessageSource(Protocol):
    async def fetch_after(self, checkpoint: Checkpoint) -> Sequence[Message]: ...


class RunManifestStore(Protocol):
    def write_manifest(self, manifest: RunManifest) -> None: ...


class RunCheckpointStore(Protocol):
    def load_required(self) -> Checkpoint: ...

    def commit(self, checkpoint: Checkpoint) -> Checkpoint: ...


class RunLockFactory(Protocol):
    def __call__(self, path: Path) -> ContextManager[object]: ...


class ReportCleanup(Protocol):
    def __call__(self, report_dir: Path) -> None: ...
