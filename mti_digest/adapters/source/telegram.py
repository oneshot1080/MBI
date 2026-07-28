"""Telegram adapters that translate provider calls into application ports."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mti_digest.domain.models import Checkpoint, Message
from mti_digest.models import TelegramConfig
from mti_digest.source import TelegramSource


@dataclass(slots=True)
class TelegramMessageSource:
    """Batch source adapter; preserves Telegram's read-only legacy client."""

    config: TelegramConfig
    legacy_source: Any | None = None

    def __post_init__(self) -> None:
        if self.legacy_source is None:
            self.legacy_source = TelegramSource(self.config)

    async def fetch_after(self, checkpoint: Checkpoint) -> tuple[Message, ...]:
        assert self.legacy_source is not None
        return await self.legacy_source.fetch_after(checkpoint.last_processed_message_id)
