"""Standalone Telegram source adapter.

Telethon is deliberately confined to this module.  The application receives
only immutable domain messages and checkpoints at this boundary.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from telethon import TelegramClient, events

from mbi.configuration.models import TelegramProviderConfig
from mbi.domain.models import Checkpoint, Message
from mbi.errors import SourceError

ClientFactory = Callable[[TelegramProviderConfig], Any]

_POLL_CATCH_UP_LIMIT = 200


@dataclass(slots=True)
class TelegramMessageSource:
    """Read Telegram messages and stream new messages in checkpoint order."""

    config: TelegramProviderConfig
    client_factory: ClientFactory | None = None
    reconnect_attempts: int = 3
    reconnect_delay_seconds: float = 1.0

    def __post_init__(self) -> None:
        if self.reconnect_attempts < 1:
            raise ValueError("reconnect_attempts must be positive")
        if self.reconnect_delay_seconds < 0:
            raise ValueError("reconnect_delay_seconds cannot be negative")
        if self.client_factory is None:
            self.client_factory = _new_client

    async def fetch_after(
        self, checkpoint: Checkpoint, *, limit: int | None = None
    ) -> tuple[Message, ...]:
        """Fetch messages strictly after ``checkpoint``, bounded by ``limit`` when set."""
        if limit is not None and limit < 1:
            raise ValueError("message limit must be positive")
        return await self._fetch(
            min_id=checkpoint.last_processed_message_id, limit=limit or 0, reverse=True
        )

    async def fetch_recent(self, limit: int) -> tuple[Message, ...]:
        """Fetch at most ``limit`` newest messages without acknowledging them."""
        if limit < 1:
            raise ValueError("recent message limit must be positive")
        return await self._fetch(limit=limit, reverse=False)

    async def fetch_unread(self) -> tuple[Message, ...]:
        """Fetch messages after Telegram's inbox read marker."""
        try:
            async with self._client() as client:
                entity = await self._resolve_entity(client)
                read_id = await _unread_checkpoint(client, entity)
                return await self._collect(client, entity, min_id=read_id, reverse=True)
        except Exception as exc:
            raise _source_error("failed to fetch MTI messages", exc) from exc

    async def latest_message_id(self) -> int:
        """Return the highest message ID currently available."""
        try:
            async with self._client() as client:
                entity = await self._resolve_entity(client)
                async for item in client.iter_messages(entity, limit=1):
                    return int(item.id)
                return 0
        except Exception as exc:
            raise _source_error("failed to fetch MTI messages", exc) from exc

    async def listen(self, checkpoint: Checkpoint) -> AsyncGenerator[Message, None]:
        """Catch up first, then stream deduplicated events across reconnects."""
        last_id = checkpoint.last_processed_message_id
        attempts = 0
        while True:
            try:
                async with self._client() as client:
                    attempts = 0
                    entity = await self._resolve_entity(client)
                    for item in await self._collect(client, entity, min_id=last_id, reverse=True):
                        last_id = item.id
                        yield item

                    queue: asyncio.Queue[Message] = asyncio.Queue()

                    async def receive(event: Any) -> None:
                        item = normalize_message(event.message, entity)
                        if item.id > last_id:
                            await queue.put(item)

                    event_filter = events.NewMessage(
                        chats=_source_channel_ref(self.config.source_channel)
                    )
                    client.add_event_handler(receive, event_filter)
                    poll_timeout = float(os.environ.get("MBI_TELEGRAM_POLL_TIMEOUT", "300.0"))
                    try:
                        while True:
                            try:
                                item = await asyncio.wait_for(queue.get(), timeout=poll_timeout)
                            except asyncio.TimeoutError:
                                if hasattr(client, "is_connected") and not client.is_connected():
                                    raise ConnectionError("Telegram client is no longer connected")
                                for missed in await self._collect(
                                    client,
                                    entity,
                                    min_id=last_id,
                                    limit=_POLL_CATCH_UP_LIMIT,
                                    reverse=True,
                                ):
                                    if missed.id > last_id:
                                        last_id = missed.id
                                        yield missed
                                continue
                            if item.id <= last_id:
                                continue
                            last_id = item.id
                            yield item
                    finally:
                        client.remove_event_handler(receive, event_filter)
            except Exception as exc:
                attempts += 1
                if attempts >= self.reconnect_attempts:
                    raise _source_error("failed to listen to MTI messages", exc) from exc
                await asyncio.sleep(self.reconnect_delay_seconds)

    def _client(self) -> Any:
        if self.client_factory is None:
            raise RuntimeError("Telegram client_factory is not configured")
        return self.client_factory(self.config)

    async def _resolve_entity(self, client: Any) -> Any:
        return await client.get_entity(_source_channel_ref(self.config.source_channel))

    async def _fetch(
        self, *, min_id: int = 0, limit: int = 0, reverse: bool
    ) -> tuple[Message, ...]:
        last_exc: Exception | None = None
        for attempt in range(self.reconnect_attempts):
            try:
                async with self._client() as client:
                    entity = await self._resolve_entity(client)
                    return await self._collect(
                        client, entity, min_id=min_id, limit=limit, reverse=reverse
                    )
            except Exception as exc:
                last_exc = exc
                if "database is locked" in str(exc).lower() and attempt + 1 < self.reconnect_attempts:
                    await asyncio.sleep(self.reconnect_delay_seconds * (attempt + 1))
                    continue
                raise _source_error("failed to fetch MTI messages", exc) from exc
        if last_exc is not None:
            raise _source_error("failed to fetch MTI messages", last_exc) from last_exc
        return ()

    async def _collect(
        self, client: Any, entity: Any, *, min_id: int = 0, limit: int = 0, reverse: bool
    ) -> tuple[Message, ...]:
        messages: dict[int, Message] = {}
        kwargs: dict[str, Any] = {"reverse": reverse}
        if min_id:
            kwargs["min_id"] = min_id
        if limit:
            kwargs["limit"] = limit
        async for item in client.iter_messages(entity, **kwargs):
            mapped = normalize_message(item, entity)
            messages[mapped.id] = mapped
        return tuple(messages[item_id] for item_id in sorted(messages))


def normalize_message(message: Any, entity: Any) -> Message:
    """Translate one untrusted Telethon object into the domain value object."""
    reply_to = getattr(message, "reply_to", None)
    forward = getattr(message, "forward", None) or getattr(message, "fwd_from", None)
    return Message(
        id=int(message.id),
        timestamp=message.date,
        text=getattr(message, "message", None) or "",
        url=_message_url(entity, int(message.id)),
        media_type=_media_type(message),
        reply_to_id=getattr(reply_to, "reply_to_msg_id", None),
        forwarded_from=_forwarded_from(forward),
    )


def _source_channel_ref(value: str) -> int | str:
    try:
        return int(value)
    except ValueError:
        return value


def _new_client(config: TelegramProviderConfig) -> TelegramClient:
    session_path = Path(str(config.session))
    if session_path.suffix == ".session" or session_path.is_file():
        try:
            import sqlite3
            with sqlite3.connect(str(session_path), timeout=5.0) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA busy_timeout=30000")
        except Exception:
            pass
    return TelegramClient(str(config.session), config.api_id, config.api_hash)


def _source_error(message: str, error: Exception) -> SourceError:
    detail = type(error).__name__
    if isinstance(error, AttributeError):
        detail = f"{detail}: {error}"
    return SourceError(f"{message} ({detail})")


async def _unread_checkpoint(client: Any, entity: Any) -> int:
    entity_id = getattr(entity, "id", None)
    async for dialog in client.iter_dialogs():
        if getattr(getattr(dialog, "entity", None), "id", None) != entity_id:
            continue
        marker = getattr(getattr(dialog, "dialog", None), "read_inbox_max_id", None)
        if isinstance(marker, int):
            return marker
        raise SourceError("Telegram dialog has no unread read marker")
    raise SourceError("Telegram source channel is not present in dialogs")


def _message_url(entity: Any, message_id: int) -> str | None:
    username = getattr(entity, "username", None)
    if isinstance(username, str) and username:
        return f"https://t.me/{username}/{message_id}"
    entity_id = getattr(entity, "id", None)
    if not isinstance(entity_id, int):
        return None
    if entity_id <= -1_000_000_000_000:
        return f"https://t.me/c/{str(abs(entity_id))[3:]}/{message_id}"
    if entity_id > 0 and (
        getattr(entity, "megagroup", False) or getattr(entity, "broadcast", False)
    ):
        return f"https://t.me/c/{entity_id}/{message_id}"
    return None


def _media_type(message: Any) -> str | None:
    media = getattr(message, "media", None)
    if media is None:
        return None
    kind = getattr(media, "kind", None)
    if isinstance(kind, str) and kind:
        return kind
    name = type(media).__name__.removeprefix("MessageMedia")
    return name.lower() or None


def _forwarded_from(forward: Any) -> str | None:
    if forward is None:
        return None
    name = getattr(forward, "from_name", None)
    if isinstance(name, str) and name:
        return name
    source = getattr(forward, "from_id", None)
    for attribute in ("user_id", "channel_id", "chat_id"):
        value = getattr(source, attribute, None)
        if isinstance(value, int):
            return str(value)
    return None
