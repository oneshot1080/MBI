"""Deterministic in-memory dispatch policies for realtime messages."""

from __future__ import annotations

from datetime import timedelta
from typing import Protocol

from mbi.domain.models import Message


class DispatchPolicy(Protocol):
    @property
    def flush_interval(self) -> timedelta | None: ...

    async def accept(self, message: Message) -> tuple[Message, ...]: ...

    async def flush(self) -> tuple[Message, ...]: ...

    async def restore(self, messages: tuple[Message, ...]) -> None: ...

    async def discard_through(self, message_id: int) -> None: ...


class ImmediateDispatchPolicy:
    @property
    def flush_interval(self) -> timedelta | None:
        return None

    async def accept(self, message: Message) -> tuple[Message, ...]:
        return (message,)

    async def flush(self) -> tuple[Message, ...]:
        return ()

    async def restore(self, messages: tuple[Message, ...]) -> None:
        return None

    async def discard_through(self, message_id: int) -> None:
        return None


class MicroBatchDispatchPolicy:
    """Accumulate unique messages; callers decide when interval deadlines are due."""

    def __init__(self, interval: timedelta, *, max_messages: int = 0) -> None:
        if interval <= timedelta():
            raise ValueError("micro-batch interval must be positive")
        self.interval = interval
        self.max_messages = max(0, max_messages)
        self._messages: dict[int, Message] = {}

    @property
    def flush_interval(self) -> timedelta:
        return self.interval

    async def accept(self, message: Message) -> tuple[Message, ...]:
        self._messages[message.id] = message
        return ()

    async def flush(self) -> tuple[Message, ...]:
        keys = sorted(self._messages)
        if self.max_messages > 0:
            keys = keys[: self.max_messages]
        messages = tuple(self._messages.pop(key) for key in keys)
        return messages

    async def restore(self, messages: tuple[Message, ...]) -> None:
        for message in messages:
            self._messages.setdefault(message.id, message)

    async def discard_through(self, message_id: int) -> None:
        self._messages = {
            item_id: item for item_id, item in self._messages.items() if item_id > message_id
        }
