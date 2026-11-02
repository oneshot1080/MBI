"""Deterministic in-memory dispatch policies for realtime messages."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any, Protocol

from mbi.domain.models import Message

logger = logging.getLogger("mbi.dispatch")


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


class AdaptiveDebounceDispatchPolicy:
    """Adaptive debounce queue for bursty realtime traffic with idle detection.

    When messages arrive:
    - Waits for `debounce_seconds` of quietness (default: 20s).
    - Caps wait time at `max_debounce_seconds` from first message (default: 60s).
    - Immediately releases if accumulated count reaches `max_messages` (default: 30).
    - Triggers `on_idle_wake` callback when waking up from an idle period (>= idle_threshold_seconds).
    """

    def __init__(
        self,
        debounce_seconds: float = 20.0,
        *,
        max_debounce_seconds: float = 60.0,
        max_messages: int = 30,
        idle_threshold_seconds: float = 900.0,
        on_idle_wake: Callable[[], Any] | None = None,
        check_interval_seconds: float = 1.0,
    ) -> None:
        if debounce_seconds <= 0:
            raise ValueError("debounce_seconds must be positive")
        self.debounce_seconds = debounce_seconds
        self.max_debounce_seconds = max(debounce_seconds, max_debounce_seconds)
        self.max_messages = max(1, max_messages)
        self.idle_threshold_seconds = max(0.0, idle_threshold_seconds)
        self.on_idle_wake = on_idle_wake
        self._check_interval = timedelta(seconds=check_interval_seconds)

        self._messages: dict[int, Message] = {}
        self._first_received_at: float | None = None
        self._last_received_at: float | None = None
        self._last_flush_at: float | None = None

    @property
    def flush_interval(self) -> timedelta:
        return self._check_interval

    async def accept(self, message: Message) -> tuple[Message, ...]:
        now = time.monotonic()
        if not self._messages:
            self._first_received_at = now
            is_idle = (
                self._last_flush_at is not None
                and (now - self._last_flush_at) >= self.idle_threshold_seconds
            )
            if (is_idle or self._last_flush_at is None) and self.on_idle_wake is not None:
                try:
                    res = self.on_idle_wake()
                    if asyncio.iscoroutine(res):
                        asyncio.create_task(res)
                except Exception as exc:
                    logger.warning("[adaptive_debounce] on_idle_wake callback failed: %s", exc)

        self._last_received_at = now
        self._messages[message.id] = message

        if len(self._messages) >= self.max_messages:
            return await self.flush(force=True)
        return ()

    async def flush(self, *, force: bool = False) -> tuple[Message, ...]:
        now = time.monotonic()
        if not self._messages:
            return ()

        time_since_last = now - (self._last_received_at or now)
        time_since_first = now - (self._first_received_at or now)

        debounce_expired = time_since_last >= self.debounce_seconds
        max_wait_expired = time_since_first >= self.max_debounce_seconds
        capacity_hit = len(self._messages) >= self.max_messages

        if not (force or debounce_expired or max_wait_expired or capacity_hit):
            return ()

        keys = sorted(self._messages)
        if self.max_messages > 0:
            keys = keys[: self.max_messages]
        released = tuple(self._messages.pop(key) for key in keys)

        self._last_flush_at = now
        if not self._messages:
            self._first_received_at = None
            self._last_received_at = None
        else:
            self._first_received_at = now
            self._last_received_at = now

        return released

    async def restore(self, messages: tuple[Message, ...]) -> None:
        for message in messages:
            self._messages.setdefault(message.id, message)
        if self._first_received_at is None and self._messages:
            now = time.monotonic()
            self._first_received_at = now
            self._last_received_at = now

    async def discard_through(self, message_id: int) -> None:
        self._messages = {
            item_id: item for item_id, item in self._messages.items() if item_id > message_id
        }
        if not self._messages:
            self._first_received_at = None
            self._last_received_at = None


__all__ = [
    "AdaptiveDebounceDispatchPolicy",
    "DispatchPolicy",
    "ImmediateDispatchPolicy",
    "MicroBatchDispatchPolicy",
]
