from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from mbi.domain.models import Message
from mbi.runtime.dispatch import (
    ImmediateDispatchPolicy,
    MicroBatchDispatchPolicy,
)


def _message(message_id: int) -> Message:
    return Message(message_id, datetime(2026, 7, 20, tzinfo=UTC), "", None, None, None, None)


@pytest.mark.asyncio
async def test_immediate_policy_releases_each_message() -> None:
    policy = ImmediateDispatchPolicy()

    assert await policy.accept(_message(11)) == (_message(11),)


@pytest.mark.asyncio
async def test_micro_batch_flush_returns_messages_in_source_order() -> None:
    policy = MicroBatchDispatchPolicy(interval=timedelta(minutes=10))
    await policy.accept(_message(12))
    await policy.accept(_message(11))

    assert [item.id for item in await policy.flush()] == [11, 12]


@pytest.mark.asyncio
async def test_micro_batch_deduplicates_replayed_messages() -> None:
    policy = MicroBatchDispatchPolicy(interval=timedelta(minutes=10))
    await policy.accept(_message(11))
    await policy.accept(_message(11))

    assert [item.id for item in await policy.flush()] == [11]


@pytest.mark.asyncio
async def test_micro_batch_flush_caps_messages_and_keeps_remainder() -> None:
    policy = MicroBatchDispatchPolicy(interval=timedelta(minutes=10), max_messages=2)
    for message_id in (11, 12, 13):
        await policy.accept(_message(message_id))

    first = await policy.flush()
    second = await policy.flush()

    assert [item.id for item in first] == [11, 12]
    assert [item.id for item in second] == [13]
    assert await policy.flush() == ()


@pytest.mark.asyncio
async def test_micro_batch_restore_keeps_unprocessed_messages_for_retry() -> None:
    policy = MicroBatchDispatchPolicy(interval=timedelta(minutes=10))
    await policy.accept(_message(11))
    await policy.accept(_message(12))
    flushed = await policy.flush()

    await policy.restore(flushed)
    await policy.accept(_message(13))

    assert [item.id for item in await policy.flush()] == [11, 12, 13]
