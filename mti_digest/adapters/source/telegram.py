"""Telegram adapters that translate provider calls into application ports."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

from telethon import events

from mti_digest.domain.models import Checkpoint, Message
from mti_digest.models import MessageRecord, TelegramConfig
from mti_digest.source import TelegramSource, _new_client, _source_channel_ref, normalize_message


@dataclass(slots=True)
class TelegramMessageSource:
    """Batch source adapter; preserves Telegram's read-only legacy client."""

    config: TelegramConfig
    legacy_source: Any | None = None
    listener_client_factory: Callable[[TelegramConfig], Any] = _new_client

    def __post_init__(self) -> None:
        if self.legacy_source is None:
            self.legacy_source = TelegramSource(self.config)

    async def fetch_after(self, checkpoint: Checkpoint) -> tuple[Message, ...]:
        assert self.legacy_source is not None
        records = await self.legacy_source.fetch_after(checkpoint.last_processed_message_id)
        return tuple(_to_domain_message(record) for record in records)

    async def listen(self) -> AsyncIterator[Message]:
        """Yield new Telegram messages without changing their read state."""
        queue: asyncio.Queue[Message] = asyncio.Queue()
        async with self.listener_client_factory(self.config) as client:
            entity = await client.get_entity(_source_channel_ref(self.config.source_channel))

            async def receive(event: Any) -> None:
                await queue.put(_to_domain_message(normalize_message(event.message, entity)))

            handler = client.add_event_handler(receive, events.NewMessage(chats=entity))
            try:
                while True:
                    yield await queue.get()
            finally:
                client.remove_event_handler(handler)


def _to_domain_message(record: MessageRecord) -> Message:
    """Copy a legacy source record at the adapter boundary into the domain value."""
    return Message(
        id=record.id,
        timestamp=record.timestamp,
        text=record.text,
        url=record.url,
        media_type=record.media_type,
        reply_to_id=record.reply_to_id,
        forwarded_from=record.forwarded_from,
    )
