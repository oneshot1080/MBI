from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from mti_digest.adapters.source.telegram import TelegramMessageSource
from mti_digest.application.ports import RealtimeMessageSource
from mti_digest.domain.models import Checkpoint, Message
from mti_digest.models import MessageRecord, TelegramConfig


@pytest.mark.asyncio
async def test_adapter_translates_checkpoint_to_legacy_message_id() -> None:
    legacy = _LegacySource()
    source = TelegramMessageSource(_config(), legacy_source=legacy)

    records = await source.fetch_after(Checkpoint(10))

    assert [record.id for record in records] == [11]
    assert legacy.seen == [10]


@pytest.mark.asyncio
async def test_adapter_maps_legacy_messages_to_new_domain_values() -> None:
    legacy = _LegacySource()
    source = TelegramMessageSource(_config(), legacy_source=legacy)

    records = await source.fetch_after(Checkpoint(10))

    assert isinstance(records[0], Message)
    assert records[0] is not legacy.record
    assert records[0].id == legacy.record.id


def test_telegram_adapter_exposes_realtime_capability() -> None:
    assert isinstance(
        TelegramMessageSource(_config(), legacy_source=_LegacySource()), RealtimeMessageSource
    )


class _LegacySource:
    def __init__(self) -> None:
        self.seen: list[int] = []
        self.record = MessageRecord(
            11, datetime(2026, 7, 20, tzinfo=UTC), "body", None, None, None, None
        )

    async def fetch_after(self, message_id: int):
        self.seen.append(message_id)
        return (self.record,)


def _config() -> TelegramConfig:
    return TelegramConfig(1, "hash", Path("session"), "source", "token", 1)
