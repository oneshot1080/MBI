from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest

from mti_digest.adapters.processing.pipeline import PipelineProcessor


@pytest.mark.asyncio
async def test_processor_adapter_reuses_legacy_pipeline_for_each_released_batch() -> None:
    pipeline = Mock()
    pipeline.run = AsyncMock()
    processor = PipelineProcessor(pipeline)

    await processor.execute((object(),))

    pipeline.run.assert_awaited_once_with(dry_run=False)
