from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from mti_digest.adapters.source.telegram import TelegramMessageSource
from mti_digest.application.ports import RealtimeMessageSource
from mti_digest.domain.models import Checkpoint, Message
from mti_digest.configuration.models import TelegramProviderConfig


class Source:
    def __init__(self) -> None:
        self.seen: list[int] = []

    async def fetch_after(self, checkpoint: int) -> tuple[Message, ...]:
        self.seen.append(checkpoint)
        return (Message(11, datetime(2026, 7, 20, tzinfo=UTC), "body", None, None, None, None),)

    async def latest_message_id(self) -> int:
        return 11


def _config() -> TelegramProviderConfig:
    return TelegramProviderConfig(1, "hash", Path("session"), "source", "token", 1)


@pytest.mark.asyncio
async def test_adapter_preserves_all_source_message_fields() -> None:
    raw = Source()
    adapter = TelegramMessageSource(_config(), source=raw)

    messages = await adapter.fetch_after(Checkpoint(10))

    assert messages == (Message(11, datetime(2026, 7, 20, tzinfo=UTC), "body", None, None, None, None),)
    assert raw.seen == [10]
    assert await adapter.latest_message_id() == 11


def test_telegram_adapter_exposes_realtime_capability() -> None:
    assert isinstance(TelegramMessageSource(_config(), source=Source()), RealtimeMessageSource)
