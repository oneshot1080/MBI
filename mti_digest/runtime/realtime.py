"""Recoverable realtime listener with catch-up-before-listen ordering."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass, field, replace

from mti_digest.application.ports import RealtimeMessageSource
from mti_digest.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mti_digest.domain.models import Message
from mti_digest.runtime.dispatch import DispatchPolicy
from mti_digest.runtime.state_machine import RealtimeStateMachine, RuntimeState


@dataclass(slots=True)
class RealtimeRuntime:
    source: RealtimeMessageSource
    operation: RunDigest
    request: RunDigestRequest
    dependencies: RunDigestDependencies
    dispatch_policy: DispatchPolicy
    state_machine: RealtimeStateMachine = field(default_factory=RealtimeStateMachine)
    _listener: AsyncIterator[Message] | None = field(default=None, init=False)
    _operation_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    async def run(self) -> None:
        """Catch up, consume the live stream, and flush on normal cancellation."""
        await self.start()
        periodic_flush = self._start_periodic_flush()
        try:
            assert self._listener is not None
            async for message in self._listener:
                await self.receive(message)
        finally:
            if periodic_flush is not None:
                periodic_flush.cancel()
                with suppress(asyncio.CancelledError):
                    await periodic_flush
            if self.state_machine.state is not RuntimeState.STOPPED:
                await self.shutdown()

    async def run_overnight_batch(self) -> None:
        await self.operation.execute(self.request, self.dependencies)

    async def start(self) -> None:
        self.state_machine.transition(RuntimeState.STARTUP_CATCH_UP)
        await self.run_overnight_batch()
        self.state_machine.transition(RuntimeState.MONITORING)
        self._listener = self.source.listen()

    async def receive(self, message: Message) -> None:
        async with self._operation_lock:
            released = await self.dispatch_policy.accept(message)
            if released:
                await self._run_messages(released)

    async def flush(self) -> None:
        async with self._operation_lock:
            self.state_machine.transition(RuntimeState.FLUSHING)
            messages = await self.dispatch_policy.flush()
            if messages:
                await self._run_messages(messages)
            self.state_machine.transition(RuntimeState.MONITORING)

    async def shutdown(self) -> None:
        if self.state_machine.state is RuntimeState.MONITORING:
            await self.flush()
        self.state_machine.transition(RuntimeState.SHUTTING_DOWN)
        if self._listener is not None:
            close = getattr(self._listener, "aclose", None)
            if close is not None:
                await close()
        self.state_machine.transition(RuntimeState.STOPPED)

    def _start_periodic_flush(self) -> asyncio.Task[None] | None:
        interval = getattr(self.dispatch_policy, "interval", None)
        if interval is None:
            return None
        return asyncio.create_task(self._flush_periodically(interval.total_seconds()))

    async def _flush_periodically(self, seconds: float) -> None:
        while True:
            await asyncio.sleep(seconds)
            if self.state_machine.state is RuntimeState.MONITORING:
                await self.flush()

    async def _run_messages(self, messages: tuple[Message, ...]) -> None:
        await self.operation.execute(replace(self.request, messages=messages), self.dependencies)
