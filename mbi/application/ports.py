"""Narrow capability-focused interfaces owned by the application layer."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path
from types import TracebackType
from typing import Protocol, Self, runtime_checkable

from mbi.application.stages import MessageChunk
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    Checkpoint,
    ChunkResult,
    DeliveryReceipt,
    Message,
    RenderedReport,
    ReportContext,
    RunManifest,
)


@runtime_checkable
class MessageSource(Protocol):
    async def fetch_after(
        self, checkpoint: Checkpoint, *, limit: int | None = None
    ) -> Sequence[Message]: ...

    async def latest_message_id(self) -> int: ...


class RealtimeListener(Protocol):
    """A live source stream which can be deterministically closed by the runtime."""

    def __aiter__(self) -> AsyncIterator[Message]: ...

    async def __anext__(self) -> Message: ...

    async def aclose(self) -> None: ...


@runtime_checkable
class RealtimeMessageSource(MessageSource, Protocol):
    def listen(self, checkpoint: Checkpoint) -> RealtimeListener: ...


class RecentMessageSource(RealtimeMessageSource, Protocol):
    """Source capability needed by bounded maintenance operations."""

    async def fetch_recent(self, limit: int) -> tuple[Message, ...]: ...


class UnreadMessageSource(Protocol):
    """Source capability needed by unread-message export tooling."""

    async def fetch_unread(self) -> tuple[Message, ...]: ...


class MaintenanceMessageSource(RecentMessageSource, UnreadMessageSource, Protocol):
    """The complete source contract used by the production application."""


class CheckpointStore(Protocol):
    def load(self) -> Checkpoint | None: ...

    def load_required(self) -> Checkpoint: ...

    def bootstrap(self, latest_id: int) -> Checkpoint: ...

    def commit(self, checkpoint: Checkpoint) -> Checkpoint: ...


class RunManifestStore(Protocol):
    def write_manifest(self, manifest: RunManifest) -> None: ...


class RunLock(Protocol):
    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...


class RunLockFactory(Protocol):
    def __call__(self, path: Path) -> RunLock: ...


class Analyzer(Protocol):
    async def extract(
        self, chunk: "MessageChunk", policy: AnalysisPolicy, run_dir: Path
    ) -> ChunkResult: ...

    async def synthesize(
        self,
        chunks: tuple[ChunkResult, ...],
        policy: AnalysisPolicy,
        expected_message_ids: frozenset[int],
        run_dir: Path,
        *,
        source_links: Mapping[int, str | None],
    ) -> AnalysisResult: ...


class ReportRenderer(Protocol):
    def render(self, analysis: AnalysisResult, context: ReportContext) -> RenderedReport: ...


class ReportStore(Protocol):
    def write(self, report: RenderedReport) -> Path: ...


class ReportPublisher(Protocol):
    async def publish(self, report: RenderedReport, report_path: Path) -> DeliveryReceipt: ...

    async def send_summary(self, report: RenderedReport) -> int: ...

    async def send_document(self, report: RenderedReport, report_path: Path) -> int: ...
