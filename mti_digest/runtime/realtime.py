"""Recoverable realtime listener with catch-up-before-listen ordering."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field, replace

from mti_digest.application.ports import RealtimeListener, RealtimeMessageSource
from mti_digest.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mti_digest.domain.models import Checkpoint, Message
from mti_digest.errors import SourceError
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
    _listener: RealtimeListener | None = field(default=None, init=False)
    _operation_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    async def run(self) -> None:
        """Catch up, monitor, reconnect on stream failure, and flush on shutdown."""
        await self.start()
        periodic_flush = self._start_periodic_flush()
        try:
            while True:
                try:
                    await self._consume_listener()
                    return
                except asyncio.CancelledError:
                    raise
                except (OSError, SourceError, TimeoutError):
                    await self._reconnect()
        finally:
            if periodic_flush is not None:
                periodic_flush.cancel()
                with suppress(asyncio.CancelledError):
                    await periodic_flush
            if self.state_machine.state is not RuntimeState.STOPPED:
                await self.shutdown()

    async def start(self) -> None:
        self.state_machine.transition(RuntimeState.STARTUP_CATCH_UP)
        checkpoint = await self._catch_up()
        self.state_machine.transition(RuntimeState.MONITORING)
        self._listener = self.source.listen(checkpoint)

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
        try:
            if self.state_machine.state is RuntimeState.MONITORING:
                await self.flush()
        finally:
            if self.state_machine.state is not RuntimeState.STOPPED:
                self.state_machine.transition(RuntimeState.SHUTTING_DOWN)
                if self._listener is not None:
                    await self._listener.aclose()
                self.state_machine.transition(RuntimeState.STOPPED)

    def _start_periodic_flush(self) -> asyncio.Task[None] | None:
        interval = self.dispatch_policy.flush_interval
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

    async def _consume_listener(self) -> None:
        if self._listener is None:
            raise RuntimeError("realtime listener is not initialized")
        async for message in self._listener:
            await self.receive(message)

    async def _reconnect(self) -> None:
        async with self._operation_lock:
            self.state_machine.transition(RuntimeState.STARTUP_CATCH_UP)
            checkpoint = await self._catch_up()
            self.state_machine.transition(RuntimeState.MONITORING)
            self._listener = self.source.listen(checkpoint)

    async def _catch_up(self) -> Checkpoint:
        outcome = await self.operation.execute(self.request, self.dependencies)
        if outcome.checkpoint is None:
            raise RuntimeError("realtime catch-up did not return a checkpoint")
        checkpoint = Checkpoint(outcome.checkpoint)
        await self.dispatch_policy.discard_through(checkpoint.last_processed_message_id)
        return checkpoint
