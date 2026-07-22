from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from mti_digest.errors import SourceError
from mti_digest.models import TelegramConfig
from mti_digest.source import TelegramSource


def config(source_channel: str = "mti_source") -> TelegramConfig:
    return TelegramConfig(
        123,
        "hash",
        Path("mti.session"),
        source_channel,
        "token",
        -10042,
    )


def msg(
    message_id: int,
    *,
    text: str | None = "message",
    unread: bool = True,
    media: object | None = None,
    reply_to_id: int | None = None,
    forwarded_from: str | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=message_id,
        date=datetime(2026, 7, 20, 8, 30, tzinfo=UTC),
        message=text,
        unread=unread,
        media=media,
        reply_to=(SimpleNamespace(reply_to_msg_id=reply_to_id) if reply_to_id else None),
        forward=(SimpleNamespace(from_name=forwarded_from) if forwarded_from else None),
    )


class FakeTelethonClient:
    def __init__(
        self,
        pages: list[list[SimpleNamespace]],
        entity: object | None = None,
        dialogs: list[object] | None = None,
    ) -> None:
        self.pages = pages
        self.entity = entity or SimpleNamespace(username="mti", id=-1001234567890)
        self.dialogs = dialogs or [
            SimpleNamespace(entity=self.entity, dialog=SimpleNamespace(read_inbox_max_id=0))
        ]
        self.send_read_acknowledge = AsyncMock()
        self.entity_requests: list[object] = []
        self.iter_requests: list[tuple[object, int, bool]] = []
        self.dialog_requests = 0

    async def __aenter__(self) -> FakeTelethonClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get_entity(self, channel: object) -> object:
        self.entity_requests.append(channel)
        return self.entity

    async def iter_messages(
        self, entity: object, *, min_id: int = 0, reverse: bool = False
    ):
        self.iter_requests.append((entity, min_id, reverse))
        for page in self.pages:
            for item in page:
                yield item

    async def iter_dialogs(self):
        self.dialog_requests += 1
        for dialog in self.dialogs:
            yield dialog


class RecentFakeTelethonClient(FakeTelethonClient):
    async def iter_messages(self, entity: object, *, limit: int = 0, reverse: bool = False):
        self.iter_requests.append((entity, limit, reverse))
        yielded = 0
        for page in self.pages:
            for item in page:
                if yielded >= limit:
                    return
                yielded += 1
                yield item


@pytest.mark.asyncio
async def test_fetch_after_returns_every_message_sorted_and_unique() -> None:
    client = FakeTelethonClient(pages=[[msg(205), msg(204)], [msg(203), msg(203)]])

    records = await TelegramSource(config(), client_factory=lambda _: client).fetch_after(202)

    assert [record.id for record in records] == [203, 204, 205]
    assert records[-1].url == "https://t.me/mti/205"
    assert client.entity_requests == ["mti_source"]
    assert client.iter_requests == [(client.entity, 202, True)]


@pytest.mark.asyncio
async def test_fetch_recent_limits_messages_and_does_not_acknowledge() -> None:
    client = RecentFakeTelethonClient(pages=[[msg(9), msg(8), msg(7), msg(6)]])

    records = await TelegramSource(config(), client_factory=lambda _: client).fetch_recent(3)

    assert [record.id for record in records] == [7, 8, 9]
    assert client.iter_requests == [(client.entity, 3, False)]
    assert client.send_read_acknowledge.await_count == 0


@pytest.mark.asyncio
async def test_fetch_unread_selects_only_unread_messages_without_acknowledging() -> None:
    client = FakeTelethonClient(
        pages=[[msg(7, unread=False), msg(5, unread=True), msg(6, unread=True), msg(5, unread=True)]],
        dialogs=[SimpleNamespace(entity=None, dialog=SimpleNamespace(read_inbox_max_id=4))],
    )
    client.dialogs[0].entity = client.entity

    records = await TelegramSource(config(), client_factory=lambda _: client).fetch_unread()

    assert [record.id for record in records] == [5, 6, 7]
    assert records[0].text == "message"
    assert client.send_read_acknowledge.await_count == 0
    assert client.dialog_requests == 1
    assert client.iter_requests == [(client.entity, 4, True)]


@pytest.mark.asyncio
async def test_numeric_source_channel_id_is_passed_to_telethon_as_integer() -> None:
    client = FakeTelethonClient(pages=[[msg(5)]])

    await TelegramSource(
        config("-1001234567890"), client_factory=lambda _: client
    ).fetch_unread()

    assert client.entity_requests == [-1001234567890]


@pytest.mark.asyncio
async def test_fetch_after_normalizes_message_metadata_and_private_link() -> None:
    client = FakeTelethonClient(
        pages=[[msg(9, text=None, media=SimpleNamespace(kind="photo"), reply_to_id=4, forwarded_from="MTI")]],
        entity=SimpleNamespace(username=None, id=-1001234567890),
    )

    record = (await TelegramSource(config(), client_factory=lambda _: client).fetch_after(1))[0]

    assert record.text == ""
    assert record.media_type == "photo"
    assert record.reply_to_id == 4
    assert record.forwarded_from == "MTI"
    assert record.url == "https://t.me/c/1234567890/9"


@pytest.mark.asyncio
async def test_fetch_after_handles_non_contiguous_ids_and_unknown_link_metadata() -> None:
    client = FakeTelethonClient(
        pages=[[msg(8), msg(3)]], entity=SimpleNamespace(username=None, id=42)
    )

    records = await TelegramSource(config(), client_factory=lambda _: client).fetch_after(1)

    assert [record.id for record in records] == [3, 8]
    assert [record.url for record in records] == [None, None]


@pytest.mark.asyncio
async def test_fetch_after_does_not_mark_messages_read() -> None:
    client = FakeTelethonClient(pages=[[msg(2)]])

    await TelegramSource(config(), client_factory=lambda _: client).fetch_after(1)

    assert client.send_read_acknowledge.await_count == 0


@pytest.mark.asyncio
async def test_fetch_after_wraps_connection_errors() -> None:
    class FailingClient(FakeTelethonClient):
        async def __aenter__(self) -> FakeTelethonClient:
            raise OSError("offline")

    with pytest.raises(SourceError, match=r"failed to fetch MTI messages \(OSError\)"):
        await TelegramSource(config(), client_factory=lambda _: FailingClient([])).fetch_after(1)


@pytest.mark.asyncio
async def test_fetch_after_includes_safe_attribute_error_detail() -> None:
    class FailingClient(FakeTelethonClient):
        async def __aenter__(self) -> FakeTelethonClient:
            raise AttributeError("missing entity attribute")

    with pytest.raises(
        SourceError,
        match=r"failed to fetch MTI messages \(AttributeError: missing entity attribute\)",
    ):
        await TelegramSource(config(), client_factory=lambda _: FailingClient([])).fetch_after(1)


@pytest.mark.asyncio
async def test_fetch_after_does_not_truncate_large_batches() -> None:
    client = FakeTelethonClient(pages=[[msg(message_id) for message_id in range(1, 203)]])

    records = await TelegramSource(config(), client_factory=lambda _: client).fetch_after(0)

    assert [record.id for record in records] == list(range(1, 203))


@pytest.mark.asyncio
async def test_latest_message_id_uses_source_channel_and_returns_newest_id() -> None:
    client = FakeTelethonClient(pages=[[msg(205), msg(204)]])

    latest_id = await TelegramSource(config(), client_factory=lambda _: client).latest_message_id()

    assert latest_id == 205
    assert client.entity_requests == ["mti_source"]
    assert client.iter_requests == [(client.entity, 0, False)]
