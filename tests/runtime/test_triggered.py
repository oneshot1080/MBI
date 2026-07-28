from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest

from mti_digest.domain.models import Checkpoint
from mti_digest.runtime.triggered import TriggeredRuntime


@pytest.mark.asyncio
async def test_triggered_runtime_fetches_after_checkpoint_once() -> None:
    source = Mock()
    source.fetch_after = AsyncMock(return_value=("message",))
    store = Mock()
    store.load_required.return_value = Checkpoint(10)
    processor = Mock()
    processor.execute = AsyncMock()
    runtime = TriggeredRuntime(source, store, processor)

    await runtime.run()

    source.fetch_after.assert_awaited_once_with(Checkpoint(10))
    processor.execute.assert_awaited_once_with(("message",))


@pytest.mark.asyncio
async def test_triggered_runtime_is_silent_when_no_messages() -> None:
    source = Mock()
    source.fetch_after = AsyncMock(return_value=())
    store = Mock()
    store.load_required.return_value = Checkpoint(10)
    processor = Mock()
    processor.execute = AsyncMock()
    runtime = TriggeredRuntime(source, store, processor)

    await runtime.run()

    processor.execute.assert_not_awaited()
