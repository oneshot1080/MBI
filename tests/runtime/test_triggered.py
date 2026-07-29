from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest

from mti_digest.runtime.triggered import TriggeredRuntime


@pytest.mark.asyncio
async def test_triggered_runtime_delegates_one_complete_lifecycle_to_run_digest() -> None:
    operation, request, dependencies = Mock(), Mock(), Mock()
    operation.execute = AsyncMock(return_value=Mock(status="delivered"))
    outcome = await TriggeredRuntime(operation, request, dependencies).run()
    operation.execute.assert_awaited_once_with(request, dependencies)
    assert outcome.status == "delivered"
