"""Fallback and rotating analysis adapter cascading across multiple LLM backends."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import cast

from mbi.application.analysis_pipeline import (
    AnalysisBackend,
    AnalysisPipeline,
    ExtractionCall,
    SynthesisCall,
)
from mbi.application.stages import JsonObject, MessageChunk
from mbi.domain.models import AnalysisPolicy, AnalysisResult, ChunkResult
from mbi.errors import AnalysisError, ConfigError

logger = logging.getLogger(__name__)


class FallbackAnalysisBackend:
    """Delegating AnalysisBackend that cascades through a list of candidate backends.

    If the active backend fails (e.g. 429 quota exhaustion, CLI failure, or timeout),
    it logs a warning, switches active backend, and delegates to the next available
    backend in the configured chain.
    """

    def __init__(
        self,
        backends: Sequence[tuple[str, AnalysisBackend]],
        *,
        strategy: str = "priority",
    ) -> None:
        if not backends:
            raise ConfigError("FallbackAnalysisBackend requires at least one backend")
        self._backends: tuple[tuple[str, AnalysisBackend], ...] = tuple(backends)
        self._strategy = strategy
        self._active_index = 0

    @property
    def active_backend_name(self) -> str:
        return self._backends[self._active_index][0]

    @property
    def backends(self) -> tuple[tuple[str, AnalysisBackend], ...]:
        return self._backends

    async def extract(self, call: ExtractionCall, artifacts: Path) -> JsonObject:
        return await self._execute(
            lambda backend, path: backend.extract(call, path),
            artifacts,
            stage="extract",
        )

    async def synthesize(self, call: SynthesisCall, artifacts: Path) -> JsonObject:
        return await self._execute(
            lambda backend, path: backend.synthesize(call, path),
            artifacts,
            stage="synthesize",
        )

    async def _execute(
        self,
        action: Callable[[AnalysisBackend, Path], Awaitable[JsonObject]],
        artifacts: Path,
        stage: str,
    ) -> JsonObject:
        num_backends = len(self._backends)
        start_index = self._active_index
        errors: list[tuple[str, Exception]] = []

        resolved_artifacts = artifacts.resolve()
        resolved_artifacts.mkdir(parents=True, exist_ok=True)

        for offset in range(num_backends):
            current_index = (start_index + offset) % num_backends
            name, backend = self._backends[current_index]
            try:
                result = await action(backend, resolved_artifacts)
                if current_index != self._active_index and self._strategy == "priority":
                    previous_name = self._backends[self._active_index][0]
                    logger.info(
                        "[fallback-analyzer] Promoting healthy provider '%s' to active provider (previously '%s')",
                        name,
                        previous_name,
                    )
                    self._active_index = current_index
                elif self._strategy == "round_robin":
                    self._active_index = (current_index + 1) % num_backends
                return result
            except AnalysisError as error:
                errors.append((name, error))
                next_name = self._backends[(current_index + 1) % num_backends][0]
                logger.warning(
                    "[fallback-analyzer] Provider '%s' failed in stage '%s' (%s). Failing over to '%s'...",
                    name,
                    stage,
                    error,
                    next_name,
                )
            except Exception as error:
                errors.append((name, error))
                logger.warning(
                    "[fallback-analyzer] Unexpected error from provider '%s' in stage '%s': %s",
                    name,
                    stage,
                    error,
                )

        error_details = "; ".join(f"[{name}: {err}]" for name, err in errors)
        raise AnalysisError(
            f"All {num_backends} analysis providers in fallback chain failed in stage '{stage}': {error_details}"
        )

    def telemetry(self) -> dict[str, int]:
        combined: dict[str, int] = {}
        for name, backend in self._backends:
            probe = getattr(backend, "telemetry", None)
            if callable(probe):
                try:
                    for k, v in probe().items():
                        int_v = int(v)
                        combined[f"{name}_{k}"] = combined.get(f"{name}_{k}", 0) + int_v
                        combined[k] = combined.get(k, 0) + int_v
                except Exception:
                    pass
        return combined

    async def warm(self, policy: AnalysisPolicy | Mapping[str, object] | None = None) -> bool:
        active_backend = self._backends[self._active_index][1]
        warmer = getattr(active_backend, "warm", None)
        if callable(warmer):
            return bool(await warmer(policy))
        return False

    def set_active_context_digest(self, digest: str | None) -> None:
        for _, backend in self._backends:
            setter = getattr(backend, "set_active_context_digest", None)
            if callable(setter):
                setter(digest)

    async def complete_json(
        self,
        system_instruction: str,
        user_content: str,
    ) -> JsonObject | None:
        for _, backend in self._backends:
            fn = getattr(backend, "complete_json", None)
            if callable(fn):
                try:
                    result = await fn(system_instruction, user_content)
                    if result is not None:
                        return cast(JsonObject, result)
                except Exception as exc:
                    logger.warning("[fallback-analyzer] complete_json failed: %s", exc)
        return None


class FallbackAnalysisAdapter:
    """Composition-facing analyzer assembled from FallbackAnalysisBackend and AnalysisPipeline."""

    def __init__(self, backend: FallbackAnalysisBackend) -> None:
        self._backend = backend
        self._pipeline = AnalysisPipeline(self._backend)

    @property
    def backend(self) -> FallbackAnalysisBackend:
        return self._backend

    def telemetry(self) -> dict[str, int]:
        return self._backend.telemetry()

    def set_active_context_digest(self, digest: str | None) -> None:
        self._backend.set_active_context_digest(digest)

    async def warm(self, policy: AnalysisPolicy | Mapping[str, object] | None = None) -> bool:
        return await self._backend.warm(policy)

    async def complete_json(
        self,
        system_instruction: str,
        user_content: str,
    ) -> JsonObject | None:
        return await self._backend.complete_json(system_instruction, user_content)

    async def extract(
        self, chunk: MessageChunk, policy: AnalysisPolicy, run_dir: Path
    ) -> ChunkResult:
        return await self._pipeline.extract(chunk, policy, run_dir)

    async def synthesize(
        self,
        chunks: tuple[ChunkResult, ...],
        policy: AnalysisPolicy,
        expected_message_ids: frozenset[int],
        run_dir: Path,
        *,
        source_links: Mapping[int, str | None],
    ) -> AnalysisResult:
        return await self._pipeline.synthesize(
            chunks, policy, expected_message_ids, run_dir, source_links=source_links
        )


__all__ = [
    "FallbackAnalysisAdapter",
    "FallbackAnalysisBackend",
]
