from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from mti_digest.adapters.source.telegram import TelegramMessageSource
from mti_digest.application.ports import RealtimeMessageSource
from mti_digest.domain.models import Checkpoint
from mti_digest.models import MessageRecord, TelegramConfig


@pytest.mark.asyncio
async def test_adapter_translates_checkpoint_to_legacy_message_id() -> None:
    legacy = _LegacySource()
    source = TelegramMessageSource(_config(), legacy_source=legacy)

    records = await source.fetch_after(Checkpoint(10))

    assert [record.id for record in records] == [11]
    assert legacy.seen == [10]


def test_telegram_adapter_exposes_realtime_capability() -> None:
    assert isinstance(TelegramMessageSource(_config(), legacy_source=_LegacySource()), RealtimeMessageSource)


class _LegacySource:
    def __init__(self) -> None:
        self.seen: list[int] = []

    async def fetch_after(self, message_id: int):
        self.seen.append(message_id)
        return (MessageRecord(11, datetime(2026, 7, 20, tzinfo=UTC), "body", None, None, None, None),)


def _config() -> TelegramConfig:
    return TelegramConfig(1, "hash", Path("session"), "source", "token", 1)
