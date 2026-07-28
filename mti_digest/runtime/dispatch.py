"""Deterministic in-memory dispatch policies for realtime messages."""

from __future__ import annotations

from collections.abc import Awaitable
from datetime import timedelta
from typing import Protocol

from mti_digest.domain.models import Message


class DispatchPolicy(Protocol):
    async def accept(self, message: Message) -> tuple[Message, ...]: ...

    async def flush(self) -> tuple[Message, ...]: ...


class ImmediateDispatchPolicy:
    async def accept(self, message: Message) -> tuple[Message, ...]:
        return (message,)

    async def flush(self) -> tuple[Message, ...]:
        return ()


class MicroBatchDispatchPolicy:
    """Accumulate unique messages; callers decide when interval deadlines are due."""

    def __init__(self, interval: timedelta) -> None:
        if interval <= timedelta():
            raise ValueError("micro-batch interval must be positive")
        self.interval = interval
        self._messages: dict[int, Message] = {}

    async def accept(self, message: Message) -> tuple[Message, ...]:
        self._messages[message.id] = message
        return ()

    async def flush(self) -> tuple[Message, ...]:
        messages = tuple(self._messages[key] for key in sorted(self._messages))
        self._messages.clear()
        return messages
