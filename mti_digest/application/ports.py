"""Narrow capability-focused interfaces owned by the application layer."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol, runtime_checkable

from mti_digest.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    ChunkResult,
    Checkpoint,
    DeliveryReceipt,
    Message,
    RenderedReport,
    ReportContext,
    RunManifest,
)


@runtime_checkable
class MessageSource(Protocol):
    async def fetch_after(self, checkpoint: Checkpoint) -> Sequence[Message]: ...

    async def latest_message_id(self) -> int: ...


@runtime_checkable
class RealtimeMessageSource(MessageSource, Protocol):
    def listen(self) -> AsyncIterator[Message]: ...


class CheckpointStore(Protocol):
    def load(self) -> Checkpoint | None: ...

    def load_required(self) -> Checkpoint: ...

    def bootstrap(self, latest_id: int) -> Checkpoint: ...

    def commit(self, checkpoint: Checkpoint) -> Checkpoint: ...


class RunManifestStore(Protocol):
    def write_manifest(self, manifest: RunManifest) -> None: ...


class RunLockFactory(Protocol):
    def __call__(self, path: Path) -> AbstractContextManager[None]: ...


class Analyzer(Protocol):
    async def extract(
        self, chunk: "MessageChunk", policy: AnalysisPolicy, run_dir: Path
    ) -> ChunkResult: ...

    async def synthesize(
        self,
        chunks: Sequence[ChunkResult],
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


from mti_digest.application.stages import MessageChunk  # noqa: E402  # imported after protocol values
