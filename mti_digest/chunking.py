"""Lossless, deterministic chunking for normalized Telegram messages."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC
from typing import Iterable

from mti_digest.models import MessageRecord


@dataclass(frozen=True, slots=True)
class MessageChunk:
    """One ordered, lossless group of input messages."""

    messages: tuple[MessageRecord, ...]

    @classmethod
    def from_messages(cls, messages: Iterable[MessageRecord]) -> "MessageChunk":
        return cls(tuple(messages))


def canonical_message_json(message: MessageRecord) -> str:
    """Serialize a record exactly as it will be supplied to an analyzer."""
    timestamp = message.timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return json.dumps(
        {
            "forwarded_from": message.forwarded_from,
            "id": message.id,
            "media_type": message.media_type,
            "reply_to_id": message.reply_to_id,
            "text": message.text,
            "timestamp": timestamp,
            "url": message.url,
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def chunk_messages(
    messages: Iterable[MessageRecord], max_messages: int, max_characters: int
) -> tuple[MessageChunk, ...]:
    """Return ordered chunks without dropping or truncating any message."""
    if max_messages <= 0 or max_characters <= 0:
        raise ValueError("max_messages and max_characters must be positive")

    chunks: list[MessageChunk] = []
    current: list[MessageRecord] = []
    current_size = 0
    for message in messages:
        size = len(canonical_message_json(message).encode("utf-8"))
        if current and (
            len(current) == max_messages or current_size + size > max_characters
        ):
            chunks.append(MessageChunk.from_messages(current))
            current, current_size = [], 0
        current.append(message)
        current_size += size
    if current:
        chunks.append(MessageChunk.from_messages(current))
    return tuple(chunks)
