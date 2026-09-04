"""Durable delivery outbox dispatcher.

Each Telegram send is recorded before the next network call, so a crash or
partial failure never loses the knowledge that the summary (or the document)
was accepted. A failed document send keeps the recorded summary receipt, and
the next drain sends only the missing part.

The store has no explicit ``summary_sent`` status: an item that is still
``pending`` but already carries a summary receipt is exactly that state.
A missing report file means nothing was dispatched (``failed``); any send
error after dispatch may have reached Telegram (``ambiguous``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from mti_digest.application.incident_ports import DeliveryOutboxRepository
from mti_digest.domain.incidents import DeliveryOutboxItem
from mti_digest.domain.models import RenderedReport
from mti_digest.errors import DeliveryError


class OutboxSender(Protocol):
    """Granular delivery capability used to drain one outbox item at a time."""

    async def send_summary(self, report: RenderedReport) -> int: ...

    async def send_document(self, report: RenderedReport, report_path: Path) -> int: ...


class OutboxDispatcher:
    """Drain committed outbox items; receipts are durable before further sends."""

    def __init__(self, outbox: DeliveryOutboxRepository, sender: OutboxSender) -> None:
        self._outbox = outbox
        self._sender = sender

    async def drain(self) -> tuple[DeliveryOutboxItem, ...]:
        drained: list[DeliveryOutboxItem] = []
        for item in self._outbox.pending():
            drained.append(await self._deliver(item))
        return tuple(drained)

    async def _deliver(self, item: DeliveryOutboxItem) -> DeliveryOutboxItem:
        report = self._load_report(item)
        summary_id = item.summary_message_id
        if summary_id is None:
            try:
                summary_id = await self._sender.send_summary(report)
            except DeliveryError as error:
                self._outbox.record_error(item.delivery_id, str(error), ambiguous=True)
                raise
            self._outbox.record_summary(item.delivery_id, summary_id)
        document_id = item.document_message_id
        if document_id is None:
            try:
                document_id = await self._sender.send_document(report, item.report_path)
            except DeliveryError as error:
                self._outbox.record_error(item.delivery_id, str(error), ambiguous=True)
                raise
            self._outbox.record_document(item.delivery_id, document_id)
        refreshed = self._outbox.get(item.delivery_id)
        if refreshed is None:
            raise DeliveryError(f"outbox item {item.delivery_id!r} disappeared during drain")
        return refreshed

    def _load_report(self, item: DeliveryOutboxItem) -> RenderedReport:
        try:
            markdown = item.report_path.read_text(encoding="utf-8")
        except OSError as error:
            detail = f"report file {item.report_path} is unreadable: {error}"
            self._outbox.record_error(item.delivery_id, detail, ambiguous=False)
            raise DeliveryError(f"outbox drain failed: {detail}") from error
        return RenderedReport(
            summary=item.summary_payload,
            markdown=markdown,
            filename=item.report_path.name,
            run_id=item.run_id,
        )


__all__ = ["OutboxDispatcher", "OutboxSender"]
