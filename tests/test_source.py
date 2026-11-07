from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from mbi.adapters.source.telegram import TelegramMessageSource
from mbi.configuration.models import TelegramProviderConfig
from mbi.domain.models import Checkpoint
from mbi.errors import SourceError


def config(channel: str = "mti_source") -> TelegramProviderConfig:
    return TelegramProviderConfig(123, "hash", Path("mti.session"), channel, "token", -10042)


def msg(message_id: int, *, text: str | None = "message", unread: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        id=message_id,
        date=datetime(2026, 7, 20, 8, 30, tzinfo=UTC),
        message=text,
        unread=unread,
        media=None,
        reply_to=None,
        forward=None,
    )


class FakeClient:
    def __init__(self, pages: list[list[SimpleNamespace]], entity: object | None = None) -> None:
        self.messages = [item for page in pages for item in page]
        self.entity = entity or SimpleNamespace(username="mti", id=-1001234567890)
        self.iter_requests: list[tuple[int, int, bool]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get_entity(self, channel: object) -> object:
        self.channel = channel
        return self.entity

    async def iter_messages(
        self, _entity: object, *, min_id: int = 0, limit: int = 0, reverse: bool = False
    ) -> AsyncIterator[SimpleNamespace]:
        self.iter_requests.append((min_id, limit, reverse))
        items = self.messages[:limit] if limit else self.messages
        for item in items:
            if item.id > min_id:
                yield item

    async def iter_dialogs(self) -> AsyncIterator[SimpleNamespace]:
        yield SimpleNamespace(entity=self.entity, dialog=SimpleNamespace(read_inbox_max_id=4))


@pytest.mark.asyncio
async def test_fetch_after_paginates_sorts_and_deduplicates() -> None:
    client = FakeClient([[msg(205), msg(204)], [msg(203), msg(203)]])

    result = await TelegramMessageSource(config(), client_factory=lambda _: client).fetch_after(
        Checkpoint(202)
    )

    assert [item.id for item in result] == [203, 204, 205]
    assert client.iter_requests == [(202, 0, True)]


@pytest.mark.asyncio
async def test_fetch_after_honours_a_bounded_limit() -> None:
    client = FakeClient([[msg(205), msg(204), msg(203)]])

    result = await TelegramMessageSource(config(), client_factory=lambda _: client).fetch_after(
        Checkpoint(202), limit=2
    )

    assert [item.id for item in result] == [204, 205]
    assert client.iter_requests == [(202, 2, True)]


@pytest.mark.asyncio
async def test_fetch_recent_is_bounded_and_does_not_acknowledge() -> None:
    client = FakeClient([[msg(9), msg(8), msg(7), msg(6)]])

    result = await TelegramMessageSource(config(), client_factory=lambda _: client).fetch_recent(3)

    assert [item.id for item in result] == [7, 8, 9]
    assert client.iter_requests == [(0, 3, False)]


@pytest.mark.asyncio
async def test_fetch_unread_uses_dialog_checkpoint_without_marking_read() -> None:
    client = FakeClient([[msg(7, unread=False), msg(5), msg(6), msg(5)]])

    result = await TelegramMessageSource(config(), client_factory=lambda _: client).fetch_unread()

    assert [item.id for item in result] == [5, 6, 7]
    assert client.iter_requests == [(4, 0, True)]


@pytest.mark.asyncio
async def test_numeric_channel_reference_is_passed_as_integer() -> None:
    client = FakeClient([[msg(5)]])

    await TelegramMessageSource(
        config("-1001234567890"), client_factory=lambda _: client
    ).fetch_after(Checkpoint(1))

    assert client.channel == -1001234567890


@pytest.mark.asyncio
async def test_source_wraps_provider_failures_with_safe_error() -> None:
    class FailingClient:
        async def __aenter__(self) -> object:
            raise OSError("offline")

        async def __aexit__(self, *_: object) -> None:
            return None

    with pytest.raises(SourceError, match=r"failed to fetch MTI messages \(OSError\)"):
        await TelegramMessageSource(config(), client_factory=lambda _: FailingClient()).fetch_after(
            Checkpoint(1)
        )
