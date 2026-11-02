from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from mbi.adapters.analysis.fallback import (
    FallbackAnalysisAdapter,
    FallbackAnalysisBackend,
)
from mbi.application.analysis_pipeline import (
    AnalysisBackend,
    ExtractionCall,
    SynthesisCall,
)
from mbi.application.stages import JsonObject, MessageChunk
from mbi.composition.builtins import create_builtin_registry
from mbi.configuration.models import ResilienceConfig
from mbi.domain.models import AnalysisPolicy, Message
from mbi.errors import AnalysisError, ConfigError


class _MockBackend:
    def __init__(self, name: str, return_value: JsonObject | None = None, error: Exception | None = None) -> None:
        self.name = name
        self.return_value = return_value or {}
        self.error = error
        self.extract_calls: list[ExtractionCall] = []
        self.synthesize_calls: list[SynthesisCall] = []

    async def extract(self, call: ExtractionCall, artifacts: Path) -> JsonObject:
        self.extract_calls.append(call)
        if self.error:
            raise self.error
        return self.return_value

    async def synthesize(self, call: SynthesisCall, artifacts: Path) -> JsonObject:
        self.synthesize_calls.append(call)
        if self.error:
            raise self.error
        return self.return_value

    def telemetry(self) -> dict[str, int]:
        return {"invocations": len(self.extract_calls) + len(self.synthesize_calls)}


def _dummy_call() -> ExtractionCall:
    chunk = MessageChunk((Message(1, "2026-10-30T00:00:00Z", "hello", None, "text", None, None),))
    policy = AnalysisPolicy("dummy-hash", (), {}, {}, {})
    return ExtractionCall(chunk, policy)


@pytest.mark.asyncio
async def test_fallback_backend_primary_success(tmp_path: Path) -> None:
    backend_a = _MockBackend("a", return_value={"status": "ok_a"})
    backend_b = _MockBackend("b", return_value={"status": "ok_b"})

    fallback = FallbackAnalysisBackend([("a", backend_a), ("b", backend_b)])
    result = await fallback.extract(_dummy_call(), tmp_path)

    assert result == {"status": "ok_a"}
    assert len(backend_a.extract_calls) == 1
    assert len(backend_b.extract_calls) == 0
    assert fallback.active_backend_name == "a"


@pytest.mark.asyncio
async def test_fallback_backend_failover_on_429(tmp_path: Path) -> None:
    backend_a = _MockBackend("a", error=AnalysisError("429 Too Many Requests: usage limit exceeded", retryable=False))
    backend_b = _MockBackend("b", return_value={"status": "ok_b"})

    fallback = FallbackAnalysisBackend([("a", backend_a), ("b", backend_b)])
    result = await fallback.extract(_dummy_call(), tmp_path)

    assert result == {"status": "ok_b"}
    assert len(backend_a.extract_calls) == 1
    assert len(backend_b.extract_calls) == 1
    # Check that healthy provider is promoted to active:
    assert fallback.active_backend_name == "b"

    # Subsequent call immediately uses 'b' without calling 'a':
    result_second = await fallback.extract(_dummy_call(), tmp_path)
    assert result_second == {"status": "ok_b"}
    assert len(backend_a.extract_calls) == 1
    assert len(backend_b.extract_calls) == 2


@pytest.mark.asyncio
async def test_fallback_backend_all_fail(tmp_path: Path) -> None:
    backend_a = _MockBackend("a", error=AnalysisError("Quota 429", retryable=False))
    backend_b = _MockBackend("b", error=AnalysisError("Process timeout", retryable=False))

    fallback = FallbackAnalysisBackend([("a", backend_a), ("b", backend_b)])
    with pytest.raises(AnalysisError, match="All 2 analysis providers in fallback chain failed"):
        await fallback.extract(_dummy_call(), tmp_path)


@pytest.mark.asyncio
async def test_fallback_backend_round_robin(tmp_path: Path) -> None:
    backend_a = _MockBackend("a", return_value={"provider": "a"})
    backend_b = _MockBackend("b", return_value={"provider": "b"})

    fallback = FallbackAnalysisBackend([("a", backend_a), ("b", backend_b)], strategy="round_robin")
    assert fallback.active_backend_name == "a"

    res1 = await fallback.extract(_dummy_call(), tmp_path)
    assert res1 == {"provider": "a"}
    assert fallback.active_backend_name == "b"

    res2 = await fallback.extract(_dummy_call(), tmp_path)
    assert res2 == {"provider": "b"}
    assert fallback.active_backend_name == "a"


def test_fallback_backend_empty_rejects() -> None:
    with pytest.raises(ConfigError, match="requires at least one backend"):
        FallbackAnalysisBackend([])


@pytest.mark.asyncio
async def test_fallback_telemetry_combines(tmp_path: Path) -> None:
    backend_a = _MockBackend("a", return_value={"status": "ok"})
    backend_b = _MockBackend("b", return_value={"status": "ok"})

    fallback = FallbackAnalysisBackend([("a", backend_a), ("b", backend_b)])
    await fallback.extract(_dummy_call(), tmp_path)

    telemetry = fallback.telemetry()
    assert telemetry.get("a_invocations") == 1
    assert telemetry.get("b_invocations") == 0
    assert telemetry.get("invocations") == 1


def test_registry_registers_fallback_and_composite() -> None:
    registry = create_builtin_registry()
    builder_fallback = registry.analyzers.resolve("fallback")
    builder_composite = registry.analyzers.resolve("composite")
    assert builder_fallback is not None
    assert builder_composite is not None

    resilience = ResilienceConfig(
        codex_timeout_seconds=60,
        codex_max_attempts=2,
        delivery_max_attempts=1,
        delivery_retry_delay_seconds=0.0,
    )
    settings = {
        "chain": ("agy", "codex", "opencode"),
        "strategy": "priority",
        "_all_providers": {
            "agy": {"binary": "agy", "model": "gemini-3.8-flash-high"},
            "codex": {"binary": "codex", "model": "gpt-5.6-luna"},
            "opencode": {"binary": "opencode", "model": "opencode/mimo-v2.5-free"},
        },
    }
    adapter = builder_fallback(settings, resilience, Path("."))
    assert isinstance(adapter, FallbackAnalysisAdapter)
    assert adapter.backend.active_backend_name == "agy"
    assert len(adapter.backend.backends) == 3
