from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from mbi.domain.models import Message
from mbi.runtime.dispatch import AdaptiveDebounceDispatchPolicy


def _msg(msg_id: int) -> Message:
    ts = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)
    return Message(msg_id, ts, f"Text {msg_id}", None, "text", None, None)


@pytest.mark.asyncio
async def test_adaptive_debounce_flushes_after_quietness() -> None:
    policy = AdaptiveDebounceDispatchPolicy(
        debounce_seconds=0.05,
        max_debounce_seconds=0.5,
        max_messages=10,
    )
    # Accept first message
    rel = await policy.accept(_msg(1))
    assert rel == ()

    # Flush immediately within debounce window -> should be empty
    assert await policy.flush() == ()

    # Wait for debounce window to expire
    await asyncio.sleep(0.06)

    # Now flush should release message 1
    released = await policy.flush()
    assert len(released) == 1
    assert released[0].id == 1


@pytest.mark.asyncio
async def test_adaptive_debounce_flushes_immediately_at_max_capacity() -> None:
    policy = AdaptiveDebounceDispatchPolicy(
        debounce_seconds=10.0,
        max_debounce_seconds=60.0,
        max_messages=3,
    )
    assert await policy.accept(_msg(1)) == ()
    assert await policy.accept(_msg(2)) == ()

    # 3rd message hits capacity (max_messages=3) -> must flush immediately!
    released = await policy.accept(_msg(3))
    assert len(released) == 3
    assert [m.id for m in released] == [1, 2, 3]


@pytest.mark.asyncio
async def test_adaptive_debounce_triggers_idle_wake() -> None:
    wake_mock = MagicMock()
    policy = AdaptiveDebounceDispatchPolicy(
        debounce_seconds=0.05,
        max_debounce_seconds=0.5,
        max_messages=10,
        idle_threshold_seconds=0.1,
        on_idle_wake=wake_mock,
    )
    # First message ever triggers wake_mock
    await policy.accept(_msg(1))
    assert wake_mock.call_count == 1

    # Second message within same batch does NOT re-trigger wake_mock
    await policy.accept(_msg(2))
    assert wake_mock.call_count == 1

    # Flush batch
    await asyncio.sleep(0.06)
    await policy.flush()

    # Now sleep past idle threshold (0.1s)
    await asyncio.sleep(0.12)

    # First message after idle period must trigger wake_mock again!
    await policy.accept(_msg(3))
    assert wake_mock.call_count == 2
