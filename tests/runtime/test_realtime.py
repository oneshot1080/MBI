from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest

from mti_digest.application.run_digest import RunDigestRequest
from mti_digest.domain.models import AnalysisPolicy, BatchWindow, Message
from mti_digest.runtime.dispatch import (
    ImmediateDispatchPolicy,
    MicroBatchDispatchPolicy,
)
from mti_digest.runtime.realtime import RealtimeRuntime
from mti_digest.runtime.state_machine import RuntimeState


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


@pytest.mark.asyncio
async def test_realtime_catches_up_before_opening_the_listener() -> None:
    events: list[str] = []
    source, operation = Mock(), Mock()
    source.listen.side_effect = lambda: events.append("listen") or _empty_listener()
    operation.execute = AsyncMock(side_effect=lambda *_: events.append("run"))
    runtime = RealtimeRuntime(source, operation, _request(), Mock(), ImmediateDispatchPolicy())
    await runtime.start()
    assert events == ["run", "listen"]


@pytest.mark.asyncio
async def test_realtime_dispatches_messages_and_flushes_before_stopping() -> None:
    source, operation = Mock(), Mock()
    source.listen.return_value = _closeable_listener()
    operation.execute = AsyncMock()
    runtime = RealtimeRuntime(
        source, operation, _request(), Mock(), MicroBatchDispatchPolicy(timedelta(minutes=1))
    )
    await runtime.start()
    await runtime.receive(_message(11))
    await runtime.shutdown()
    assert operation.execute.await_count == 2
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
