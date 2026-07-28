"""Expose the established pipeline as a processor port for realtime runtime."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class PipelineProcessor:
    pipeline: Any

    async def execute(self, _messages: object) -> None:
        """Re-fetch after durable checkpoint to preserve at-least-once semantics."""
        await self.pipeline.run(dry_run=False)
