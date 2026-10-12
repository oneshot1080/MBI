from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import cast

import pytest

from mbi.adapters.analysis.agy import (
    AgyAnalysisAdapter,
    AgyCliAnalyzer,
    _extract_json_from_text,
    _parse_agy_output,
)
from mbi.application.analysis_pipeline import ExtractionCall, SynthesisCall
from mbi.application.stages import MessageChunk
from mbi.composition.builtins import create_builtin_registry
from mbi.configuration.models import ResilienceConfig
from mbi.domain.models import AnalysisPolicy
from mbi.errors import AnalysisError, ConfigError


def _resilience() -> ResilienceConfig:
    return ResilienceConfig(
        codex_timeout_seconds=60,
        codex_max_attempts=2,
        delivery_max_attempts=1,
        delivery_retry_delay_seconds=0.0,
    )


class _FakeProcess:
    def __init__(self, stdout: bytes, stderr: bytes = b"", returncode: int = 0) -> None:
        self._stdout = stdout
        self._stderr = stderr
        self.returncode = returncode
        self.pid = 12345
        self.killed = False

    async def communicate(self, input: bytes | None = None) -> tuple[bytes, bytes]:
        return self._stdout, self._stderr

    def terminate(self) -> None:
        self.killed = True

    def kill(self) -> None:
        self.killed = True


def test_extract_json_from_text_accepts_fenced_and_plain_json() -> None:
    assert _extract_json_from_text('```json\n{"accounts": []}\n```') == {"accounts": []}
    assert _extract_json_from_text('Here is the output:\n{"accounts": []}\nDone.') == {"accounts": []}
    assert _extract_json_from_text('{"accounts": [{"id": 1}]}') == {"accounts": [{"id": 1}]}


def test_extract_json_from_text_rejects_missing_or_malformed() -> None:
    with pytest.raises(AnalysisError, match="no JSON object"):
        _extract_json_from_text("no json here")
    with pytest.raises(AnalysisError, match="malformed JSON"):
        _extract_json_from_text('{"accounts": [}')


def test_parse_agy_output_prefers_structured_output() -> None:
    event = {
        "conversation_id": "test-123",
        "status": "SUCCESS",
        "structured_output": {"contract_version": "v1", "overview": "all good"},
        "response": '{"contract_version": "v0"}',
    }
    parsed = _parse_agy_output(json.dumps(event))
    assert parsed["contract_version"] == "v1"
    assert parsed["overview"] == "all good"


def test_parse_agy_output_falls_back_to_response_text() -> None:
    event = {
        "conversation_id": "test-456",
        "status": "SUCCESS",
        "response": '```json\n{"contract_version": "v1", "overview": "from response"}\n```',
    }
    parsed = _parse_agy_output(json.dumps(event))
    assert parsed["contract_version"] == "v1"
    assert parsed["overview"] == "from response"


def test_parse_agy_output_handles_embedded_json_in_stdout_stream() -> None:
    stdout = 'some log line\n{"status": "SUCCESS", "structured_output": {"accounts": []}}\nsome trailing log'
    parsed = _parse_agy_output(stdout)
    assert parsed == {"accounts": []}


@pytest.mark.asyncio
async def test_extract_runs_agy_with_flags_and_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        seen["args"] = args
        seen["cwd"] = kwargs.get("cwd")
        seen["env"] = kwargs.get("env")
        payload = json.dumps({"accounts": {}})
        response_json = json.dumps({
            "status": "SUCCESS",
            "structured_output": {"accounts": {}},
        })
        return _FakeProcess(response_json.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = AgyCliAnalyzer(
        {"binary": "agy", "model": "gemini-3.8-flash-high", "reasoning_effort": "high"},
        _resilience(),
        platform="posix",
    )

    result = await analyzer.extract(
        ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path
    )

    args = seen["args"]
    assert args[0] == "agy"
    assert "--output-format" in args and "json" in args
    assert "--json-schema" in args
    assert "--model" in args and "gemini-3.8-flash-high" in args
    assert "--disable-slash-commands" in args
    assert "--dangerously-skip-permissions" in args
    assert "--effort" in args and "high" in args
    assert seen["cwd"] == str(tmp_path)
    assert result == {"accounts": []}


@pytest.mark.asyncio
async def test_synthesize_maps_message_accounts_to_processed_excluded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        payload = {
            "status": "SUCCESS",
            "structured_output": {
                "contract_version": "v1",
                "message_accounts": {
                    "101": {"message_id": 101, "disposition": "processed"},
                    "102": {"message_id": 102, "disposition": "excluded"},
                },
                "overview": "summary",
                "duplicate_groups": [],
                "findings": [],
            },
        }
        return _FakeProcess(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = AgyCliAnalyzer(
        {"binary": "agy", "model": "gemini-3.8-flash-high"},
        _resilience(),
        platform="posix",
    )

    result = await analyzer.synthesize(
        SynthesisCall((), AnalysisPolicy("hash"), (101, 102), {101: None, 102: None}),
        tmp_path,
    )

    assert result["processed_message_ids"] == [101]
    assert result["excluded_message_ids"] == [102]
    assert "message_accounts" not in result


def test_invalid_reasoning_effort_raises_config_error() -> None:
    with pytest.raises(ConfigError, match="invalid agy reasoning_effort"):
        AgyCliAnalyzer(
            {"binary": "agy", "reasoning_effort": "ultra"},
            _resilience(),
            platform="posix",
        )


def test_default_model_is_gemini_flash() -> None:
    analyzer = AgyCliAnalyzer({"binary": "agy"}, _resilience(), platform="posix")
    assert analyzer._model == "gemini-3.8-flash-high"


@pytest.mark.asyncio
async def test_extract_rejects_nonzero_exit_with_redacted_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(b"", b"fatal: token=SECRET_KEY_12345", returncode=1)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = AgyCliAnalyzer({"binary": "agy"}, _resilience(), platform="posix")

    with pytest.raises(AnalysisError) as exc_info:
        await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)

    msg = str(exc_info.value)
    assert "Agy exited with status 1" in msg
    assert "SECRET_KEY_12345" not in msg
    assert "[REDACTED]" in msg


@pytest.mark.asyncio
async def test_extract_handles_timeout_and_kills_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    killed_processes = []
    monkeypatch.setattr(
        "mbi.adapters.analysis.agy._kill_process_group",
        lambda proc: killed_processes.append(proc),
    )
    proc = _FakeProcess(b"")

    async def hang(*args: object, **kwargs: object) -> _FakeProcess:
        async def slow_communicate(input: bytes | None = None) -> tuple[bytes, bytes]:
            await asyncio.sleep(10.0)
            return b"", b""

        proc.communicate = slow_communicate  # type: ignore[method-assign]
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", hang)
    resilience = ResilienceConfig(
        codex_timeout_seconds=0,
        codex_max_attempts=1,
        delivery_max_attempts=1,
        delivery_retry_delay_seconds=0.0,
    )
    analyzer = AgyCliAnalyzer({"binary": "agy"}, resilience, platform="posix")

    with pytest.raises(AnalysisError, match="timed out"):
        await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)

    assert len(killed_processes) == 1
    assert killed_processes[0] is proc


def test_child_environment_keeps_proxy_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp:8080")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")

    analyzer = AgyCliAnalyzer({"binary": "agy"}, _resilience(), platform="posix")
    env = analyzer._child_environment()
    assert env["HTTPS_PROXY"] == "http://proxy.corp:8080"
    assert env["NO_PROXY"] == "127.0.0.1,localhost"


def test_create_builtin_registry_registers_agy() -> None:
    registry = create_builtin_registry()
    assert "agy" in registry.analyzers._builders
    adapter = registry.analyzers.resolve("agy")(
        {"binary": "agy", "model": "gemini-3.8-flash-high"}, _resilience(), Path(".")
    )
    assert isinstance(adapter, AgyAnalysisAdapter)
