from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest

from mbi.application.run_digest import RunDigestRequest
from mbi.domain.models import AnalysisPolicy, BatchWindow, Checkpoint, Message, RunOutcome
from mbi.errors import AnalysisError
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
async def test_catch_up_pages_until_drained_and_listens_from_committed_checkpoint() -> None:
    source, operation = Mock(), Mock()
    source.listen.return_value = _empty_listener()
    operation.execute = AsyncMock(
        side_effect=[
            _outcome(150),
            RunOutcome("no_new_messages", "test-run", checkpoint=150),
        ]
    )
    runtime = RealtimeRuntime(
        source,
        operation,
        _request(),
        Mock(),
        ImmediateDispatchPolicy(),
        catch_up_page_messages=100,
    )

    await runtime.start()

    assert operation.execute.await_count == 2
    first_request = operation.execute.await_args_list[0].args[0]
    assert first_request.fetch_limit == 100
    source.listen.assert_called_once_with(Checkpoint(150))


@pytest.mark.asyncio
async def test_catch_up_throttles_large_backlog_without_skipping_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mbi.runtime.realtime._CATCH_UP_THROTTLE_SECONDS", 0.01)
    source, operation = Mock(), Mock()
    source.listen.return_value = _empty_listener()
    operation.execute = AsyncMock(
        side_effect=[
            _outcome(100),
            _outcome(200),
            _outcome(300),
            RunOutcome("no_new_messages", "test-run", checkpoint=300),
        ]
    )
    statuses: list[tuple[str, str | None]] = []
    runtime = RealtimeRuntime(
        source,
        operation,
        _request(),
        Mock(),
        ImmediateDispatchPolicy(),
        catch_up_page_messages=100,
        max_catch_up_messages=200,
        status_callback=lambda reason, message: statuses.append((reason, message)),
    )

    await runtime.start()

    assert operation.execute.await_count == 4
    assert [reason for reason, _ in statuses].count("catch_up_throttled") >= 1
    assert statuses[-1][0] == "listening"
    source.listen.assert_called_once_with(Checkpoint(300))


@pytest.mark.asyncio
async def test_flush_failure_keeps_uncommitted_messages_buffered() -> None:
    source, operation = Mock(), Mock()
    policy = MicroBatchDispatchPolicy(timedelta(minutes=1))
    runtime = RealtimeRuntime(source, operation, _request(), Mock(), policy)
    runtime.state_machine.state = RuntimeState.MONITORING
    await runtime.receive(_message(11))
    operation.execute = AsyncMock(side_effect=AnalysisError("codex failed"))

    with pytest.raises(AnalysisError, match="codex failed"):
        await runtime.flush()

    assert runtime.state_machine.state is RuntimeState.MONITORING
    assert [item.id for item in await policy.flush()] == [11]


@pytest.mark.asyncio
async def test_periodic_flush_retries_after_analysis_error_without_dying(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mbi.runtime.realtime._ANALYSIS_BACKOFF_START_SECONDS", 0.01)
    monkeypatch.setattr("mbi.runtime.realtime._ANALYSIS_BACKOFF_MAX_SECONDS", 0.02)
    source, operation = Mock(), Mock()
    policy = MicroBatchDispatchPolicy(timedelta(minutes=1))
    runtime = RealtimeRuntime(source, operation, _request(), Mock(), policy)
    runtime.state_machine.state = RuntimeState.MONITORING
    await runtime.receive(_message(11))
    attempts = 0

    async def execute(*_args: object) -> RunOutcome:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise AnalysisError("codex failed")
        return _outcome(11)

    operation.execute = AsyncMock(side_effect=execute)

    task = asyncio.create_task(runtime._flush_periodically(0.01))
    for _ in range(200):
        await asyncio.sleep(0.01)
        if operation.execute.await_count >= 2:
            break
    await asyncio.sleep(0.05)

    assert operation.execute.await_count >= 2
    assert not task.done()
    assert runtime.state_machine.state is RuntimeState.MONITORING
    assert await policy.flush() == ()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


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
