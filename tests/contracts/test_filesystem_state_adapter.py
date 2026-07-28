from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock

from mti_digest.adapters.state.filesystem import FilesystemCheckpointStore
from mti_digest.domain.models import Checkpoint
from mti_digest.state import PipelineState


def test_state_adapter_maps_pipeline_state_to_checkpoint() -> None:
    state = Mock()
    state.load_required.return_value = PipelineState(10, datetime(2026, 7, 20, tzinfo=UTC))
    state.commit.return_value = PipelineState(11, datetime(2026, 7, 20, tzinfo=UTC))
    store = FilesystemCheckpointStore(state)

    assert store.load_required() == Checkpoint(10)
    assert store.commit(Checkpoint(11)) == Checkpoint(11)
    state.commit.assert_called_once_with(11)
