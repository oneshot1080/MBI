"""Configurable typed chain that owns all analyzer accounting invariants."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from mbi.application.stages import (
    ArtifactNamespaces,
    JsonObject,
    MessageChunk,
    chunk_messages,
    validate_extraction,
    validate_synthesis,
)
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    BatchWindow,
    ChunkResult,
    Message,
)


@dataclass(frozen=True, slots=True)
class ExtractionCall:
    chunk: MessageChunk
    policy: AnalysisPolicy


@dataclass(frozen=True, slots=True)
class SynthesisCall:
    chunks: tuple[ChunkResult, ...]
    policy: AnalysisPolicy
    expected_message_ids: tuple[int, ...]
    source_links: Mapping[int, str | None]


class AnalysisBackend(Protocol):
    """Provider boundary: invoke a model and map its JSON, nothing more."""

    async def extract(self, call: ExtractionCall, artifacts: Path) -> JsonObject: ...

    async def synthesize(self, call: SynthesisCall, artifacts: Path) -> JsonObject: ...


@dataclass(frozen=True, slots=True)
class PipelineConfiguration:
    stage_order: tuple[str, ...] = (
        "sanitize-project",
        "chunk",
        "extract",
        "accounting-validation",
        "synthesize",
        "final-validation",
    )


class AnalysisPipeline:
    """Run a fixed typed stage chain; providers never validate their own output."""

    def __init__(
        self, backend: AnalysisBackend, configuration: PipelineConfiguration | None = None
    ) -> None:
        self._backend = backend
        self._configuration = configuration or PipelineConfiguration()
        self._validate_stage_order()

    def set_active_context_digest(self, digest: str | None) -> None:
        if hasattr(self._backend, "set_active_context_digest"):
            self._backend.set_active_context_digest(digest)

    async def analyze(
        self, messages: Sequence[Message], policy: AnalysisPolicy, batch: BatchWindow, run_dir: Path
    ) -> AnalysisResult:
        artifacts = ArtifactNamespaces(run_dir)
        sanitized = self._sanitize(tuple(messages), artifacts)
        chunks = self._chunk(sanitized, batch, artifacts)
        extracted = await self._extract(chunks, policy, artifacts)
        validated = self._validate_extraction(extracted, policy, artifacts)
        source_links = {message.id: message.url for message in sanitized}
        payload = await self._backend.synthesize(
            SynthesisCall(
                validated, policy, tuple(message.id for message in sanitized), source_links
            ),
            artifacts.stage("synthesize"),
        )
        return self._validate_synthesis(payload, policy, source_links, artifacts)

    async def extract(
        self, chunk: MessageChunk, policy: AnalysisPolicy, run_dir: Path
    ) -> ChunkResult:
        artifacts = ArtifactNamespaces(run_dir)
        sanitized = self._sanitize(chunk.messages, artifacts)
        extracted = await self._extract((MessageChunk(sanitized),), policy, artifacts)
        return self._validate_extraction(extracted, policy, artifacts)[0]

    async def synthesize(
        self,
        chunks: Sequence[ChunkResult],
        policy: AnalysisPolicy,
        expected_message_ids: frozenset[int],
        run_dir: Path,
        *,
        source_links: Mapping[int, str | None],
    ) -> AnalysisResult:
        artifacts = ArtifactNamespaces(run_dir)
        payload = await self._backend.synthesize(
            SynthesisCall(tuple(chunks), policy, tuple(sorted(expected_message_ids)), source_links),
            artifacts.stage("synthesize"),
        )
        return self._validate_synthesis(payload, policy, source_links, artifacts)

    def _sanitize(
        self, messages: tuple[Message, ...], artifacts: ArtifactNamespaces
    ) -> tuple[Message, ...]:
        result = tuple(
            Message(
                message.id,
                message.timestamp,
                message.text.replace("\x00", ""),
                message.url,
                message.media_type,
                message.reply_to_id,
                message.forwarded_from,
            )
            for message in messages
        )
        (artifacts.stage("sanitize-project") / "message-ids.txt").write_text(
            "\n".join(str(message.id) for message in result), encoding="utf-8"
        )
        return result

    def _chunk(
        self, messages: tuple[Message, ...], batch: BatchWindow, artifacts: ArtifactNamespaces
    ) -> tuple[MessageChunk, ...]:
        chunks = chunk_messages(messages, batch.messages_per_batch, batch.max_characters)
        (artifacts.stage("chunk") / "chunk-count.txt").write_text(
            str(len(chunks)), encoding="utf-8"
        )
        return chunks

    async def _extract(
        self, chunks: Sequence[MessageChunk], policy: AnalysisPolicy, artifacts: ArtifactNamespaces
    ) -> tuple[tuple[MessageChunk, JsonObject], ...]:
        extracted: list[tuple[MessageChunk, JsonObject]] = []
        for index, chunk in enumerate(chunks):
            payload = await self._backend.extract(
                ExtractionCall(chunk, policy), artifacts.stage("extract", f"chunk-{index:04d}")
            )
            extracted.append((chunk, payload))
        return tuple(extracted)

    def _validate_extraction(
        self,
        values: Sequence[tuple[MessageChunk, JsonObject]],
        policy: AnalysisPolicy,
        artifacts: ArtifactNamespaces,
    ) -> tuple[ChunkResult, ...]:
        results: list[ChunkResult] = []
        for index, (chunk, payload) in enumerate(values):
            result = validate_extraction(
                payload,
                {message.id for message in chunk.messages},
                {rule.id for rule in policy.rules},
                _schema_dir(policy),
                {rule.id: rule.priority for rule in policy.rules},
                policy.priorities,
                {rule.id: rule.admission for rule in policy.rules},
            )
            results.append(replace(result, chunk_index=index))
        (artifacts.stage("accounting-validation") / "validated-chunks.txt").write_text(
            str(len(results)), encoding="utf-8"
        )
        return tuple(results)

    def _validate_synthesis(
        self,
        payload: JsonObject,
        policy: AnalysisPolicy,
        source_links: Mapping[int, str | None],
        artifacts: ArtifactNamespaces,
    ) -> AnalysisResult:
        result = validate_synthesis(
            payload,
            set(source_links),
            {rule.id for rule in policy.rules},
            _schema_dir(policy),
            source_links,
            set(policy.priorities) or None,
            {rule.id: rule.priority for rule in policy.rules},
            policy.priorities,
        )
        (artifacts.stage("final-validation") / "accounted-message-ids.txt").write_text(
            "\n".join(map(str, (*result.processed_message_ids, *result.excluded_message_ids))),
            encoding="utf-8",
        )
        return result

    def _validate_stage_order(self) -> None:
        expected = PipelineConfiguration().stage_order
        if self._configuration.stage_order != expected:
            raise ValueError(
                f"unsupported analysis stage order: {self._configuration.stage_order!r}"
            )


def _schema_dir(policy: AnalysisPolicy | None = None) -> Path:
    if policy is not None and policy.schema_directory:
        candidate = Path(policy.schema_directory)
        if not candidate.is_absolute():
            candidate = Path(__file__).parents[2] / candidate
        if candidate.is_dir():
            return candidate
    return Path(__file__).parents[1] / "schemas"


__all__ = [
    "AnalysisBackend",
    "AnalysisPipeline",
    "ExtractionCall",
    "PipelineConfiguration",
    "SynthesisCall",
]
