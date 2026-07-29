"""Deterministic in-memory dispatch policies for realtime messages."""

from __future__ import annotations

from datetime import timedelta
from typing import Protocol

from mti_digest.domain.models import Message


class DispatchPolicy(Protocol):
    @property
    def flush_interval(self) -> timedelta | None: ...

    async def accept(self, message: Message) -> tuple[Message, ...]: ...

    async def flush(self) -> tuple[Message, ...]: ...

    async def discard_through(self, message_id: int) -> None: ...


class ImmediateDispatchPolicy:
    @property
    def flush_interval(self) -> timedelta | None:
        return None

    async def accept(self, message: Message) -> tuple[Message, ...]:
        return (message,)

    async def flush(self) -> tuple[Message, ...]:
        return ()

    async def discard_through(self, message_id: int) -> None:
        return None


class MicroBatchDispatchPolicy:
    """Accumulate unique messages; callers decide when interval deadlines are due."""

    def __init__(self, interval: timedelta) -> None:
        if interval <= timedelta():
            raise ValueError("micro-batch interval must be positive")
        self.interval = interval
        self._messages: dict[int, Message] = {}

    @property
    def flush_interval(self) -> timedelta:
        return self.interval

    async def accept(self, message: Message) -> tuple[Message, ...]:
        self._messages[message.id] = message
        return ()

    async def flush(self) -> tuple[Message, ...]:
        messages = tuple(self._messages[key] for key in sorted(self._messages))
        self._messages.clear()
        return messages

    async def discard_through(self, message_id: int) -> None:
        self._messages = {
            item_id: item for item_id, item in self._messages.items() if item_id > message_id
        }
