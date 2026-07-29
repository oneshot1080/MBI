"""Read-only Telegram source adapter for MTI messages."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from telethon import TelegramClient

from .errors import SourceError
from .domain.models import Message
from .configuration.models import TelegramProviderConfig


ClientFactory = Callable[[TelegramProviderConfig], Any]


class TelegramSource:
    """Collect Telegram messages without changing their read state."""

    def __init__(
        self, config: TelegramProviderConfig, client_factory: ClientFactory | None = None
    ) -> None:
        self._config = config
        self._client_factory = client_factory or _new_client

    async def latest_message_id(self) -> int:
        """Return the newest available message ID, or zero for an empty channel."""
        try:
            async with self._client_factory(self._config) as client:
                entity = await client.get_entity(_source_channel_ref(self._config.source_channel))
                async for message in client.iter_messages(entity):
                    return int(message.id)
        except Exception as exc:
            raise _source_error("failed to fetch MTI messages", exc) from exc
        return 0

    async def fetch_after(self, message_id: int) -> tuple[Message, ...]:
        """Fetch every message after a checkpoint in deterministic ID order."""
        records: dict[int, Message] = {}
        try:
            async with self._client_factory(self._config) as client:
                entity = await client.get_entity(_source_channel_ref(self._config.source_channel))
                async for message in client.iter_messages(
                    entity, min_id=message_id, reverse=True
                ):
                    records[message.id] = normalize_message(message, entity)
        except Exception as exc:
            raise _source_error("failed to fetch MTI messages", exc) from exc
        return tuple(records[key] for key in sorted(records))

    async def fetch_recent(self, limit: int) -> tuple[Message, ...]:
        """Fetch at most ``limit`` newest messages without acknowledging them."""
        if limit < 1:
            raise ValueError("recent message limit must be positive")
        records: dict[int, Message] = {}
        try:
            async with self._client_factory(self._config) as client:
                entity = await client.get_entity(_source_channel_ref(self._config.source_channel))
                async for message in client.iter_messages(entity, limit=limit):
                    records[message.id] = normalize_message(message, entity)
        except Exception as exc:
            raise _source_error("failed to fetch recent MTI messages", exc) from exc
        return tuple(records[key] for key in sorted(records))

    async def fetch_unread(self) -> tuple[Message, ...]:
        """Fetch messages currently marked unread without acknowledging them."""
        records: dict[int, Message] = {}
        try:
            async with self._client_factory(self._config) as client:
                entity = await client.get_entity(_source_channel_ref(self._config.source_channel))
                read_id = await _unread_checkpoint(client, entity)
                async for message in client.iter_messages(entity, min_id=read_id, reverse=True):
                    records[message.id] = normalize_message(message, entity)
        except Exception as exc:
            raise _source_error("failed to fetch unread MTI messages", exc) from exc
        return tuple(records[key] for key in sorted(records))


def normalize_message(message: Any, entity: Any) -> Message:
    """Convert a Telethon message to the stable digest record shape."""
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
    """Pass numeric Telegram IDs as IDs; leave usernames and links unchanged."""
    try:
        return int(value)
    except ValueError:
        return value


def _source_error(message: str, error: Exception) -> SourceError:
    """Expose a safe exception class for operator diagnostics, never its value."""
    detail = type(error).__name__
    if isinstance(error, AttributeError):
        detail = f"{detail}: {error}"
    return SourceError(f"{message} ({detail})")


async def _unread_checkpoint(client: Any, entity: Any) -> int:
    """Find the Telegram inbox read marker for the resolved channel entity."""
    entity_id = getattr(entity, "id", None)
    async for dialog in client.iter_dialogs():
        dialog_entity = getattr(dialog, "entity", None)
        if getattr(dialog_entity, "id", None) != entity_id:
            continue
        marker = getattr(getattr(dialog, "dialog", None), "read_inbox_max_id", None)
        if isinstance(marker, int):
            return marker
        raise SourceError("Telegram dialog has no unread read marker")
    raise SourceError("Telegram source channel is not present in dialogs")


def _new_client(config: TelegramProviderConfig) -> TelegramClient:
    return TelegramClient(str(config.session), config.api_id, config.api_hash)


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
    name = type(media).__name__
    if name.startswith("MessageMedia"):
        name = name.removeprefix("MessageMedia")
    return name.lower() or None


def _forwarded_from(forward: Any) -> str | None:
    if forward is None:
        return None
    name = getattr(forward, "from_name", None)
    if isinstance(name, str) and name:
        return name
    source = getattr(forward, "from_id", None)
    if source is None:
        return None
    for attribute in ("user_id", "channel_id", "chat_id"):
        value = getattr(source, attribute, None)
        if isinstance(value, int):
            return str(value)
    return None
