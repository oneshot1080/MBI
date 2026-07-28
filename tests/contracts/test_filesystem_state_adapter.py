from __future__ import annotations


from mti_digest.adapters.state.filesystem import FilesystemCheckpointStore
from mti_digest.domain.models import Checkpoint


def test_state_adapter_maps_existing_state_to_checkpoint(tmp_path) -> None:
    store = FilesystemCheckpointStore(tmp_path)
    store.state_path.write_text(
        '{"last_processed_message_id":10,"updated_at":"2026-07-20T00:00:00Z"}',
        encoding="utf-8",
    )

    assert store.load_required() == Checkpoint(10)
    assert store.commit(Checkpoint(11)) == Checkpoint(11)
    assert store.load().last_processed_message_id == 11
