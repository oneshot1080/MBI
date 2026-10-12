from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest

from mbi.application.run_digest import RunDigestRequest
from mbi.domain.models import AnalysisPolicy, BatchWindow, Checkpoint, Message, RunOutcome
from mbi.runtime.dispatch import (
    ImmediateDispatchPolicy,
    MicroBatchDispatchPolicy,
)
from mbi.runtime.realtime import RealtimeRuntime
from mbi.runtime.state_machine import RuntimeState


def _request() -> RunDigestRequest:
    from pathlib import Path
    from zoneinfo import ZoneInfo

    return RunDigestRequest(
        AnalysisPolicy("rules"),
        BatchWindow(1, 100),
        ZoneInfo("UTC"),
        Path("reports"),
        Path("run.lock"),
        1,
    )


def _message(message_id: int) -> Message:
    return Message(message_id, datetime(2026, 7, 20, tzinfo=UTC), "body", None, None, None, None)


def _outcome(checkpoint: int | None = 100) -> RunOutcome:
    return RunOutcome("delivered", "test-run", checkpoint=checkpoint)


@pytest.mark.asyncio
async def test_realtime_opens_listener_at_committed_catch_up_checkpoint() -> None:
    events: list[str] = []
    source, operation = Mock(), Mock()
    source.listen.side_effect = (
        lambda checkpoint: events.append(f"listen:{checkpoint.last_processed_message_id}")
        or _empty_listener()
    )
    operation.execute = AsyncMock(side_effect=lambda *_: events.append("run") or _outcome())
    runtime = RealtimeRuntime(source, operation, _request(), Mock(), ImmediateDispatchPolicy())
    await runtime.start()
    assert events == ["run", "listen:100"]
    source.listen.assert_called_once_with(Checkpoint(100))


@pytest.mark.asyncio
async def test_realtime_dispatches_messages_and_flushes_before_stopping() -> None:
    source, operation = Mock(), Mock()
    source.listen.return_value = _closeable_listener()
    operation.execute = AsyncMock(return_value=_outcome())
    runtime = RealtimeRuntime(
        source, operation, _request(), Mock(), MicroBatchDispatchPolicy(timedelta(minutes=1))
    )
    await runtime.start()
    await runtime.receive(_message(11))
    await runtime.shutdown()
    assert operation.execute.await_count == 2
    assert runtime.state_machine.state is RuntimeState.STOPPED


@pytest.mark.asyncio
async def test_realtime_reconnects_after_listener_failure_and_catches_up_before_listening() -> None:
    events: list[str] = []
    source, operation = Mock(), Mock()
    source.listen.side_effect = [
        _failing_listener(OSError("network disconnected")),
        _empty_listener(),
    ]
    operation.execute = AsyncMock(side_effect=lambda *_: events.append("catch-up") or _outcome())
    runtime = RealtimeRuntime(source, operation, _request(), Mock(), ImmediateDispatchPolicy())

    await runtime.run()

    assert events == ["catch-up", "catch-up"]
    assert source.listen.call_count == 2
    assert runtime.state_machine.state is RuntimeState.STOPPED


@pytest.mark.asyncio
async def test_realtime_shutdown_stops_and_closes_listener_when_flush_fails() -> None:
    source, operation = Mock(), Mock()
    listener = _closeable_listener()
    source.listen.return_value = listener
    operation.execute = AsyncMock(side_effect=[_outcome(), RuntimeError("publisher unavailable")])
    runtime = RealtimeRuntime(
        source, operation, _request(), Mock(), MicroBatchDispatchPolicy(timedelta(minutes=1))
    )
    await runtime.start()
    await runtime.receive(_message(11))

    with pytest.raises(RuntimeError, match="publisher unavailable"):
        await runtime.shutdown()

    assert listener.closed
    assert runtime.state_machine.state is RuntimeState.STOPPED


@pytest.mark.asyncio
async def test_reconnect_discards_buffered_messages_already_in_catch_up_checkpoint() -> None:
    source, operation = Mock(), Mock()
    source.listen.return_value = _closeable_listener()
    operation.execute = AsyncMock(side_effect=[_outcome(10), _outcome(11)])
    runtime = RealtimeRuntime(
        source, operation, _request(), Mock(), MicroBatchDispatchPolicy(timedelta(minutes=1))
    )
    await runtime.start()
    await runtime.receive(_message(11))

    await runtime._reconnect()
    await runtime.shutdown()

    assert operation.execute.await_count == 2


@pytest.mark.asyncio
async def test_realtime_cancellation_flushes_pending_messages_before_stopping() -> None:
    source, operation = Mock(), Mock()
    listener = _blocking_listener()
    source.listen.return_value = listener
    operation.execute = AsyncMock(return_value=_outcome())
    runtime = RealtimeRuntime(
        source, operation, _request(), Mock(), MicroBatchDispatchPolicy(timedelta(minutes=1))
    )
    task = asyncio.create_task(runtime.run())
    await listener.started.wait()
    await runtime.receive(_message(11))

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert operation.execute.await_count == 2
    assert listener.closed
    assert runtime.state_machine.state is RuntimeState.STOPPED


@pytest.mark.asyncio
async def test_realtime_shutdown_from_startup_catch_up_transitions_cleanly() -> None:
    source, operation = Mock(), Mock()
    runtime = RealtimeRuntime(source, operation, _request(), Mock(), ImmediateDispatchPolicy())
    runtime.state_machine.state = RuntimeState.STARTUP_CATCH_UP
    await runtime.shutdown()
    assert runtime.state_machine.state is RuntimeState.STOPPED



async def _empty_listener():
    if False:
        yield _message(0)


class _closeable_listener:
    def __init__(self) -> None:
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration

    async def aclose(self) -> None:
        self.closed = True


async def _failing_listener(error: Exception):
    raise error
    yield _message(0)


class _blocking_listener:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self) -> Message:
        self.started.set()
        await asyncio.Future()
        raise StopAsyncIteration

    async def aclose(self) -> None:
        self.closed = True
