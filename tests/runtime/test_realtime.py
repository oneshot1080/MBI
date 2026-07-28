from __future__ import annotations

from unittest.mock import AsyncMock, Mock
import asyncio
from datetime import timedelta

import pytest

from mti_digest.domain.models import Checkpoint
from mti_digest.runtime.dispatch import ImmediateDispatchPolicy, MicroBatchDispatchPolicy
from mti_digest.runtime.realtime import RealtimeRuntime


@pytest.mark.asyncio
async def test_startup_catch_up_commits_before_listener_opens() -> None:
    events: list[str] = []
    source = Mock()

    async def fetch_after(checkpoint):
        events.append("fetch_after")
        return ("backlog",)

    source.fetch_after = fetch_after
    source.listen.side_effect = lambda: events.append("listen") or _empty_listener()
    store = Mock()
    store.load_required.return_value = Checkpoint(10)
    processor = Mock()

    async def execute(messages):
        events.append("process")

    processor.execute = execute
    runtime = RealtimeRuntime(source, store, processor, ImmediateDispatchPolicy())

    await runtime.start()

    assert events == ["fetch_after", "process", "listen"]


@pytest.mark.asyncio
async def test_shutdown_flushes_then_closes_listener() -> None:
    events: list[str] = []
    source = Mock()
    source.fetch_after = AsyncMock(return_value=())
    listener = _closeable_listener(events)
    source.listen.return_value = listener
    store = Mock()
    store.load_required.return_value = Checkpoint(10)
    processor = Mock()
    processor.execute = AsyncMock(side_effect=lambda messages: events.append("process"))
    runtime = RealtimeRuntime(source, store, processor, MicroBatchDispatchPolicy(__import__("datetime").timedelta(minutes=10)))
    await runtime.start()
    await runtime.receive(type("Message", (), {"id": 11})())

    await runtime.shutdown()

    assert events == ["process", "close_listener"]


@pytest.mark.asyncio
async def test_run_consumes_listener_then_flushes_before_exit() -> None:
    source = Mock()
    source.fetch_after = AsyncMock(return_value=())
    source.listen.return_value = _listener_with(type("Message", (), {"id": 11})())
    store = Mock()
    store.load_required.return_value = Checkpoint(10)
    processor = Mock()
    processor.execute = AsyncMock()
    runtime = RealtimeRuntime(source, store, processor, ImmediateDispatchPolicy())

    await runtime.run()

    processor.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_micro_batch_flushes_at_interval_while_listener_is_open() -> None:
    events: list[str] = []
    source = Mock()
    source.fetch_after = AsyncMock(return_value=())
    source.listen.return_value = _slow_listener(type("Message", (), {"id": 11})(), events)
    store = Mock()
    store.load_required.return_value = Checkpoint(10)
    processor = Mock()
    processor.execute = AsyncMock(side_effect=lambda _messages: events.append("process"))
    runtime = RealtimeRuntime(source, store, processor, MicroBatchDispatchPolicy(timedelta(milliseconds=5)))

    await runtime.run()

    processor.execute.assert_awaited_once()
    assert events.index("process") < events.index("listener_closed")


async def _empty_listener():
    if False:
        yield None  # pragma: no cover


class _closeable_listener:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration

    async def aclose(self) -> None:
        self.events.append("close_listener")


async def _listener_with(message):
    yield message


async def _slow_listener(message, events: list[str]):
    yield message
    events.append("listener_open")
    await asyncio.sleep(0.02)
    events.append("listener_closed")
