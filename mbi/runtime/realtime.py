"""Recoverable realtime listener with catch-up-before-listen ordering."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace

from mbi.application.ports import RealtimeListener, RealtimeMessageSource
from mbi.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mbi.domain.models import Checkpoint, Message
from mbi.errors import DigestError, SourceError
from mbi.runtime.dispatch import DispatchPolicy
from mbi.runtime.state_machine import RealtimeStateMachine, RuntimeState

logger = logging.getLogger("mbi.realtime")

_ANALYSIS_BACKOFF_START_SECONDS = 60.0
_ANALYSIS_BACKOFF_MAX_SECONDS = 1800.0
_CATCH_UP_THROTTLE_SECONDS = 30.0


@dataclass(slots=True)
class RealtimeRuntime:
    source: RealtimeMessageSource
    operation: RunDigest
    request: RunDigestRequest
    dependencies: RunDigestDependencies
    dispatch_policy: DispatchPolicy
    catch_up_page_messages: int = 0  # 0 keeps the legacy single-pass catch-up
    max_catch_up_messages: int = 0  # 0 disables the throttled-catch-up guardrail
    status_callback: Callable[[str, str | None], None] | None = None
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
        self._notify_status("listening", None)

    async def receive(self, message: Message) -> None:
        async with self._operation_lock:
            released = await self.dispatch_policy.accept(message)
            if released:
                await self._run_messages(released)

    async def flush(self) -> None:
        async with self._operation_lock:
            self.state_machine.transition(RuntimeState.FLUSHING)
            messages = await self.dispatch_policy.flush()
            try:
                if messages:
                    await self._run_messages(messages)
            except Exception:
                await self._restore_uncommitted(messages)
                raise
            finally:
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
        delay = seconds
        backoff: float | None = None
        while True:
            await asyncio.sleep(delay)
            if self.state_machine.state is not RuntimeState.MONITORING:
                delay = seconds
                continue
            try:
                await self.flush()
            except DigestError as error:
                backoff = (
                    _ANALYSIS_BACKOFF_START_SECONDS
                    if backoff is None
                    else min(backoff * 2, _ANALYSIS_BACKOFF_MAX_SECONDS)
                )
                delay = max(seconds, backoff)
                logger.warning(
                    "Realtime flush failed; buffered messages kept, retrying in %.0fs: %s",
                    delay,
                    error,
                )
            else:
                backoff = None
                delay = seconds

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
            self._notify_status("listening", None)

    async def _catch_up(self) -> Checkpoint:
        page = self.catch_up_page_messages
        limit = self.max_catch_up_messages
        request = self.request if page <= 0 else replace(self.request, fetch_limit=page)
        previous_id: int | None = None
        processed = 0
        while True:
            outcome = await self.operation.execute(request, self.dependencies)
            if outcome.checkpoint is None:
                raise RuntimeError("realtime catch-up did not return a checkpoint")
            checkpoint = Checkpoint(outcome.checkpoint)
            await self.dispatch_policy.discard_through(checkpoint.last_processed_message_id)
            if page <= 0 or outcome.status == "no_new_messages":
                return checkpoint
            if checkpoint.last_processed_message_id == previous_id:
                return checkpoint
            previous_id = checkpoint.last_processed_message_id
            if limit <= 0:
                continue
            processed += page
            if processed < limit:
                continue
            # Throttle a very large backlog without skipping it: the checkpoint
            # never moves past unprocessed messages, so work resumes from here.
            self._notify_status(
                "catch_up_throttled",
                f"Đã xử lý {processed} tin trong một đợt catch-up; tạm nghỉ "
                f"{int(_CATCH_UP_THROTTLE_SECONDS)}s trước khi xử lý phần tồn đọng còn lại.",
            )
            logger.warning(
                "Realtime catch-up throttled after %d messages; pausing %.0fs before continuing",
                processed,
                _CATCH_UP_THROTTLE_SECONDS,
            )
            await asyncio.sleep(_CATCH_UP_THROTTLE_SECONDS)
            processed = 0

    def _notify_status(self, reason: str, message: str | None) -> None:
        if self.status_callback is None:
            return
        try:
            self.status_callback(reason, message)
        except Exception:
            logger.debug("Realtime status callback failed", exc_info=True)

    async def _restore_uncommitted(self, messages: tuple[Message, ...]) -> None:
        """Keep buffered messages that were not durably committed by the failed run."""
        if not messages:
            return
        try:
            stored = self.dependencies.checkpoints.load()
        except Exception:
            stored = None
        floor = getattr(stored, "last_processed_message_id", 0) if stored is not None else 0
        pending = (
            tuple(message for message in messages if message.id > floor)
            if isinstance(floor, int)
            else messages
        )
        if pending:
            await self.dispatch_policy.restore(pending)
