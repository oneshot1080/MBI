"""Narrow capability-focused interfaces owned by the application layer."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Protocol, runtime_checkable

from mti_digest.domain.models import AnalysisPolicy, AnalysisResult, Checkpoint, DeliveryReceipt, Message, Report


@runtime_checkable
class MessageSource(Protocol):
    async def fetch_after(self, checkpoint: Checkpoint) -> Sequence[Message]: ...


@runtime_checkable
class RealtimeMessageSource(MessageSource, Protocol):
    def listen(self) -> AsyncIterator[Message]: ...


class CheckpointStore(Protocol):
    def load_required(self) -> Checkpoint: ...

    def commit(self, checkpoint: Checkpoint) -> Checkpoint: ...


class Analyzer(Protocol):
    async def analyze(
        self, messages: Sequence[Message], policy: AnalysisPolicy
    ) -> AnalysisResult: ...


class ReportRenderer(Protocol):
    def render(self, analysis: AnalysisResult, messages: Sequence[Message]) -> Report: ...


class ReportStore(Protocol):
    def write(self, report: Report) -> object: ...


class ReportPublisher(Protocol):
    async def publish(self, report: Report, report_path: object) -> DeliveryReceipt: ...
