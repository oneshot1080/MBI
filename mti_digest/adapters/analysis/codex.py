"""Codex analysis adapter; stage details stay outside application services."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from mti_digest.chunking import MessageChunk
from mti_digest.codex import CodexRunner
from mti_digest.configuration.models import ProductionConfig
from mti_digest.domain.models import AnalysisPolicy, AnalysisResult, ChunkResult


class CodexAnalysisAdapter:
    """Adapt the provider runner to the application analyzer port."""

    def __init__(self, config: ProductionConfig) -> None:
        self._runner = CodexRunner(config)

    async def extract(
        self, chunk: MessageChunk, policy: AnalysisPolicy, run_dir: Path
    ) -> ChunkResult:
        return await self._runner.extract(chunk, policy.projection(), run_dir)

    async def synthesize(
        self,
        chunks: Sequence[ChunkResult],
        policy: AnalysisPolicy,
        expected_message_ids: frozenset[int],
        run_dir: Path,
        *,
        source_links: Mapping[int, str | None],
    ) -> AnalysisResult:
        return await self._runner.synthesize(
            chunks, policy.projection(), set(expected_message_ids), run_dir, source_links=source_links
        )
