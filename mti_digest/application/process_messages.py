"""Shared delivery-first processing use case.

The use case owns the ordering invariant.  Infrastructure stays outside: callers
provide analysis, rendering, persistence, publication and checkpoint adapters.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mti_digest.domain.models import DeliveryReceipt, Message, RenderedReport


@dataclass(frozen=True, slots=True)
class ProcessOutcome:
    report: RenderedReport
    report_path: Path
    receipt: DeliveryReceipt
    checkpoint: int


@dataclass(slots=True)
class ProcessMessagesUseCase:
    """Analyze, render, publish, then atomically advance a source checkpoint."""

    analyze: Callable[[Sequence[Message]], Awaitable[object]]
    render: Callable[[object, Sequence[Message]], RenderedReport]
    write_report: Callable[[RenderedReport], Path]
    publish: Callable[[RenderedReport, Path], Awaitable[DeliveryReceipt]]
    commit_checkpoint: Callable[[int], Any]
    on_delivered: Callable[[], None] | None = None

    async def execute(
        self, messages: Sequence[Message], *, dry_run: bool = False
    ) -> ProcessOutcome:
        if dry_run:
            raise ValueError("dry_run requires a processor with a non-delivery execution path")
        ordered = tuple(sorted(messages, key=lambda item: item.id))
        if not ordered:
            raise ValueError("cannot process an empty message sequence")
        analysis = await self.analyze(ordered)
        report = self.render(analysis, ordered)
        report_path = self.write_report(report)
        receipt = await self.publish(report, report_path)
        if self.on_delivered is not None:
            self.on_delivered()
        self.commit_checkpoint(ordered[-1].id)
        return ProcessOutcome(report, report_path, receipt, ordered[-1].id)
