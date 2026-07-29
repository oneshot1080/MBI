from __future__ import annotations

import asyncio
from builtins import anext
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mti_digest.adapters.source.telegram import TelegramMessageSource
from mti_digest.configuration.models import TelegramProviderConfig
from mti_digest.domain.models import Checkpoint, Message


def config(channel: str = "mti_source") -> TelegramProviderConfig:
    return TelegramProviderConfig(123, "hash", Path("mti.session"), channel, "token", -10042)


def message(message_id: int, text: str = "message") -> SimpleNamespace:
    return SimpleNamespace(
        id=message_id,
        date=datetime(2026, 7, 20, 8, 30, tzinfo=UTC),
        message=text,
        media=None,
        reply_to=None,
        forward=None,
    )


class FakeClient:
    def __init__(self, messages: list[SimpleNamespace], *, entity: object | None = None) -> None:
        self.messages = messages
        self.entity = entity or SimpleNamespace(username="mti", id=-1001234567890)
        self.handler = None
        self.requests: list[tuple[int, bool]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get_entity(self, channel: object) -> object:
        self.channel = channel
        return self.entity

    async def iter_messages(
        self, _entity: object, *, min_id: int = 0, reverse: bool = False
    ) -> AsyncIterator[SimpleNamespace]:
        self.requests.append((min_id, reverse))
        for item in self.messages:
            if item.id > min_id:
                yield item

    def add_event_handler(self, callback: Any, _event_filter: Any) -> None:
        self.handler = callback

    def remove_event_handler(self, callback: Any, _event_filter: Any) -> None:
        assert callback is self.handler


@pytest.mark.asyncio
async def test_source_contract_maps_telethon_messages_to_domain() -> None:
    client = FakeClient([message(3), message(2), message(2)])
    source = TelegramMessageSource(config(), client_factory=lambda _: client)

    result = await source.fetch_after(Checkpoint(1))

    assert result == (
        Message(
            2,
            datetime(2026, 7, 20, 8, 30, tzinfo=UTC),
            "message",
            "https://t.me/mti/2",
            None,
            None,
            None,
        ),
        Message(
            3,
            datetime(2026, 7, 20, 8, 30, tzinfo=UTC),
            "message",
            "https://t.me/mti/3",
            None,
            None,
            None,
        ),
    )
    assert client.requests == [(1, True)]


@pytest.mark.asyncio
async def test_source_contract_catches_up_before_realtime_events_and_orders_checkpoint() -> None:
    client = FakeClient([message(11)])
    source = TelegramMessageSource(config(), client_factory=lambda _: client)
    stream = source.listen(Checkpoint(10))

    assert (await asyncio.wait_for(anext(stream), 2)).id == 11

    next_item = asyncio.create_task(asyncio.wait_for(anext(stream), 2))
    for _ in range(2000):
        if client.handler is not None:
            break
        await asyncio.sleep(0)
    assert client.handler is not None
    await client.handler(SimpleNamespace(message=message(14)))
    await client.handler(SimpleNamespace(message=message(14)))
    await client.handler(SimpleNamespace(message=message(13)))
    assert (await next_item).id == 14

    next_item = asyncio.create_task(asyncio.wait_for(anext(stream), 2))
    await client.handler(SimpleNamespace(message=message(13)))
    await client.handler(SimpleNamespace(message=message(14)))
    await client.handler(SimpleNamespace(message=message(15)))
    assert (await next_item).id == 15
    await asyncio.wait_for(stream.aclose(), 2)


@pytest.mark.asyncio
async def test_source_contract_reconnects_after_connection_failure() -> None:
    class FailingClient:
        async def __aenter__(self) -> Any:
            raise ConnectionError("offline")

        async def __aexit__(self, *_: object) -> None:
            return None

    recovered = FakeClient([])
    clients = iter([FailingClient()])
    source = TelegramMessageSource(
        config(), client_factory=lambda _: next(clients, recovered), reconnect_delay_seconds=0
    )
    stream = source.listen(Checkpoint(20))

    # The adapter establishes the handler after reconnect; consume through a task-safe helper.
    async def first_event() -> Message:
        async for item in stream:
            return item
        raise AssertionError("stream ended")

    result_task = asyncio.create_task(first_event())
    while recovered.handler is None:  # noqa: ASYNC110 - awaits a test double callback
        await asyncio.sleep(0)
    await recovered.handler(SimpleNamespace(message=message(21)))
    assert (await result_task).id == 21
    await stream.aclose()


@pytest.mark.asyncio
async def test_source_contract_private_channel_normalization_and_media_metadata() -> None:
    raw = message(9, text="")
    raw.media = SimpleNamespace(kind="photo")
    raw.reply_to = SimpleNamespace(reply_to_msg_id=4)
    raw.forward = SimpleNamespace(from_name="MTI")
    client = FakeClient([raw], entity=SimpleNamespace(username=None, id=-1001234567890))

    result = await TelegramMessageSource(config(), client_factory=lambda _: client).fetch_after(
        Checkpoint(1)
    )

    assert result[0].text == ""
    assert result[0].media_type == "photo"
    assert result[0].reply_to_id == 4
    assert result[0].forwarded_from == "MTI"
    assert result[0].url == "https://t.me/c/1234567890/9"
