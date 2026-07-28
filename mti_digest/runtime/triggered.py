"""One-shot runtime used by systemd timers."""

from __future__ import annotations

from dataclasses import dataclass

from mti_digest.application.ports import CheckpointStore, MessageSource
from mti_digest.application.process_messages import ProcessMessagesUseCase


@dataclass(slots=True)
class TriggeredRuntime:
    """Fetch once after the durable checkpoint and process only new messages."""

    source: MessageSource
    checkpoint_store: CheckpointStore
    processor: ProcessMessagesUseCase

    async def run(self) -> None:
        checkpoint = self.checkpoint_store.load_required()
        messages = await self.source.fetch_after(checkpoint)
        if messages:
            await self.processor.execute(messages)
