"""Filesystem checkpoint adapter over the legacy durable state store."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mti_digest.domain.models import Checkpoint


@dataclass(slots=True)
class FilesystemCheckpointStore:
    state: Any

    def load_required(self) -> Checkpoint:
        return Checkpoint(self.state.load_required().last_processed_message_id)

    def commit(self, checkpoint: Checkpoint) -> Checkpoint:
        state = self.state.commit(checkpoint.last_processed_message_id)
        return Checkpoint(state.last_processed_message_id)
