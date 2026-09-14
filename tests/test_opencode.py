from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from mbi.adapters.analysis.opencode import (
    OpencodeCliAnalyzer,
    _collect_text,
    _extract_json,
    _output_schema,
)
from mbi.application.analysis_pipeline import ExtractionCall, SynthesisCall
from mbi.application.stages import MessageChunk
from mbi.configuration.models import ResilienceConfig
from mbi.domain.models import AnalysisPolicy
from mbi.errors import AnalysisError


def test_collect_text_aggregates_text_events_only() -> None:
    stdout = "\n".join(
        [
            json.dumps({"type": "step_start", "part": {}}),
            json.dumps({"type": "text", "part": {"type": "text", "text": '{"a":'}}),
            "not-json-at-all",
            json.dumps({"type": "text", "part": {"type": "text", "text": " 1}"}}),
            json.dumps({"type": "step_finish", "part": {"reason": "stop"}}),
        ]
    )

    assert _collect_text(stdout) == '{"a": 1}'


def test_extract_json_accepts_fenced_and_prose_wrapped_payload() -> None:
    assert _extract_json('```json\n{"accounts": []}\n```') == {"accounts": []}
    assert _extract_json('Here is the result:\n{"accounts": []}\nDone.') == {"accounts": []}


def test_extract_json_rejects_missing_object() -> None:
    with pytest.raises(AnalysisError, match="no JSON object"):
        _extract_json("no braces here")


def test_extract_json_rejects_malformed_json() -> None:
    with pytest.raises(AnalysisError, match="malformed JSON"):
        _extract_json('{"accounts": [}')


def test_artifacts_remain_writable_by_the_runtime_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mbi.adapters.analysis.opencode import OpencodeCliAnalyzer

    analyzer = OpencodeCliAnalyzer(
        {"binary": "opencode", "model": "opencode/mimo-v2.5-free"}, _resilience(), platform="posix"
    )
    artifact_dir = tmp_path / "extract-0000"
    artifact_dir.mkdir()
    artifact = artifact_dir / "input.json"
    artifact.write_text("{}", encoding="utf-8")
    modes: list[int] = []
    monkeypatch.setattr(os, "chmod", lambda _path, mode: modes.append(mode))

    analyzer._restrict(artifact_dir, directory=True)
    analyzer._restrict(artifact)

    assert modes == [0o770, 0o660]


def _resilience() -> ResilienceConfig:
    return ResilienceConfig(
        codex_timeout_seconds=60,
        codex_max_attempts=2,
        delivery_max_attempts=1,
        delivery_retry_delay_seconds=0.0,
    )


class _FakeProcess:
    def __init__(self, stdout: bytes, returncode: int = 0) -> None:
        self._stdout = stdout
        self.returncode = returncode

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout, b""

    def terminate(self) -> None: ...

    def kill(self) -> None: ...


@pytest.mark.asyncio
async def test_extract_runs_opencode_with_json_format_and_collects_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mbi.adapters.analysis.opencode import OpencodeCliAnalyzer

    seen: dict[str, object] = {}

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        seen["args"] = args
        seen["env"] = kwargs["env"]
        payload = json.dumps({"accounts": []})
        line = json.dumps({"type": "text", "part": {"type": "text", "text": payload}})
        return _FakeProcess(line.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = OpencodeCliAnalyzer(
        {"binary": "opencode", "model": "opencode/mimo-v2.5-free"},
        _resilience(),
        platform="posix",
    )

    result = await analyzer.extract(
        ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path
    )

    args = seen["args"]
    assert args[0] == "opencode"
    assert "--format" in args and "json" in args
    assert "-m" in args and "opencode/mimo-v2.5-free" in args
    assert "--dir" in args
    assert result == {"accounts": []}


@pytest.mark.asyncio
async def test_synthesize_maps_message_accounts_to_processed_excluded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mbi.adapters.analysis.opencode import OpencodeCliAnalyzer

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        payload = json.dumps(
            {
                "message_accounts": {
                    "7": {"message_id": 7, "disposition": "processed"},
                    "8": {"message_id": 8, "disposition": "excluded"},
                }
            }
        )
        line = json.dumps({"type": "text", "part": {"type": "text", "text": payload}})
        return _FakeProcess(line.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = OpencodeCliAnalyzer(
        {"binary": "opencode", "model": "opencode/mimo-v2.5-free"},
        _resilience(),
        platform="posix",
    )

    result = await analyzer.synthesize(
        SynthesisCall((), AnalysisPolicy("hash"), (7, 8), {7: None, 8: None}),
        tmp_path,
    )

    assert result["processed_message_ids"] == [7]
    assert result["excluded_message_ids"] == [8]


@pytest.mark.asyncio
async def test_extract_uses_default_model_when_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mbi.adapters.analysis.opencode import OpencodeCliAnalyzer

    seen: dict[str, object] = {}

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        seen["args"] = args
        line = json.dumps({"type": "text", "part": {"type": "text", "text": "{}"}})
        return _FakeProcess(line.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = OpencodeCliAnalyzer({"binary": "opencode"}, _resilience(), platform="posix")

    await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)

    args = seen["args"]
    assert "opencode/mimo-v2.5-free" in args


@pytest.mark.asyncio
async def test_extract_rejects_nonzero_exit_with_redacted_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mbi.adapters.analysis.opencode import OpencodeCliAnalyzer

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        proc = _FakeProcess(b"{}", returncode=1)

        async def communicate() -> tuple[bytes, bytes]:
            return b"", b"boom api_key=SECRET-123"

        proc.communicate = communicate  # type: ignore[method-assign]
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = OpencodeCliAnalyzer({"binary": "opencode"}, _resilience(), platform="posix")

    with pytest.raises(AnalysisError) as exc_info:
        await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)

    assert "status 1" in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)
    assert "SECRET-123" not in str(exc_info.value)


def test_missing_binary_raises_config_error() -> None:
    from mbi.adapters.analysis.opencode import OpencodeCliAnalyzer
    from mbi.errors import ConfigError

    with pytest.raises(ConfigError, match="missing opencode provider setting: binary"):
        OpencodeCliAnalyzer({}, _resilience(), platform="posix")


def test_child_environment_drops_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mbi.adapters.analysis.opencode import OpencodeCliAnalyzer

    monkeypatch.setenv("MTI_BOT_TOKEN", "must-not-leak")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:8080")
    analyzer = OpencodeCliAnalyzer({"binary": "opencode"}, _resilience(), platform="posix")

    child_env = analyzer._child_environment()

    assert child_env["HTTPS_PROXY"] == "http://proxy:8080"
    assert "MTI_BOT_TOKEN" not in child_env
    assert "HOME" in child_env or "PATH" in child_env


def test_builtin_registry_resolves_opencode_without_breaking_codex() -> None:
    from mbi.composition.builtins import create_builtin_registry

    registry = create_builtin_registry()

    assert "opencode" in registry.analyzers.names()
    assert "codex" in registry.analyzers.names()


def test_opencode_adapter_exposes_analyzer_contract() -> None:
    from mbi.adapters.analysis.opencode import OpencodeAnalysisAdapter

    adapter = OpencodeAnalysisAdapter(
        {"binary": "opencode", "model": "opencode/mimo-v2.5-free"},
        _resilience(),
        Path("/tmp/work"),
    )

    assert hasattr(adapter, "extract")
    assert hasattr(adapter, "synthesize")


def test_retry_backend_uses_custom_label() -> None:
    from mbi.adapters.analysis.codex import RetryingAnalysisBackend

    class AlwaysFail:
        async def extract(self, call, artifacts: Path) -> dict[str, object]:
            raise AnalysisError("down")

        async def synthesize(self, call, artifacts: Path) -> dict[str, object]:
            raise AnalysisError("down")

    backend = RetryingAnalysisBackend(AlwaysFail(), attempts=1, label="OpenCode")

    with pytest.raises(AnalysisError, match="OpenCode failed after 1 attempt"):
        asyncio.run(
            backend.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), Path("/tmp"))
        )


def _opencode_analyzer() -> OpencodeCliAnalyzer:
    return OpencodeCliAnalyzer(
        {"binary": "opencode", "model": "opencode/mimo-v2.5-free"},
        _resilience(),
        platform="posix",
    )


def test_output_schema_uses_profile_directory_when_configured() -> None:
    schemas = Path(__file__).resolve().parents[1] / "mbi" / "schemas"
    schema = _output_schema("synthesize", {7}, schemas, "config/profiles/mti/schemas")
    findings = schema["properties"]["findings"]["items"]
    assert "summary_components" in findings["properties"]


def test_prompt_uses_profile_prompt_when_configured() -> None:
    prompt = _opencode_analyzer()._prompt(
        "synthesize",
        {"prompts": {"synthesize": "config/profiles/mti/prompts/synthesize.md"}},
    )
    assert "summary_components" in prompt
