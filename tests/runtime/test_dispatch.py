from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from mti_digest.domain.models import Message
from mti_digest.runtime.dispatch import (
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
