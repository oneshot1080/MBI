from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path

import pytest

from mbi.adapters.analysis.codex import CodexCliAnalyzer, RetryingAnalysisBackend
from mbi.application.analysis_pipeline import ExtractionCall
from mbi.application.stages import MessageChunk
from mbi.configuration.models import ResilienceConfig
from mbi.domain.models import AnalysisPolicy
from mbi.errors import AnalysisError


@pytest.mark.asyncio
async def test_retry_policy_retries_transport_failure_without_owning_validation(
    tmp_path: Path,
) -> None:
    class FlakyTransport:
        def __init__(self) -> None:
            self.calls = 0

        async def extract(self, call: ExtractionCall, artifacts: Path) -> dict[str, object]:
            self.calls += 1
            if self.calls == 1:
                raise AnalysisError("temporary transport failure")
            return {"accounts": []}

        async def synthesize(self, call, artifacts: Path) -> dict[str, object]:
            return {}

    transport = FlakyTransport()
    backend = RetryingAnalysisBackend(transport, attempts=2)

    payload = await backend.extract(
        ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path
    )

    assert payload == {"accounts": []}
    assert transport.calls == 2


def test_normalize_extraction_reconciles_matched_without_rule_ids():
    from mbi.adapters.analysis.codex import CodexCliAnalyzer

    payload = {
        "accounts": {
            "101": {
                "message_id": 101,
                "disposition": "matched",
                "matched_rule_ids": [],
            },
            "102": {
                "message_id": 102,
                "disposition": "excluded",
                "matched_rule_ids": ["some-rule"],
            },
            "103": {
                "message_id": 103,
                "disposition": "matched",
                "matched_rule_ids": ["valid-rule"],
            },
        }
    }
    normalized = CodexCliAnalyzer._normalize_extraction(payload)
    accounts = normalized["accounts"]
    assert accounts[0]["message_id"] == 101
    assert accounts[0]["disposition"] == "excluded"
    assert accounts[0]["matched_rule_ids"] == []

    assert accounts[1]["message_id"] == 102
    assert accounts[1]["disposition"] == "excluded"
    assert accounts[1]["matched_rule_ids"] == []

    assert accounts[2]["message_id"] == 103
    assert accounts[2]["disposition"] == "matched"
    assert accounts[2]["matched_rule_ids"] == ["valid-rule"]


def test_child_environment_keeps_proxy_vars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:8080")
    monkeypatch.setenv("NO_PROXY", "localhost")
    analyzer = CodexCliAnalyzer(
        {"binary": "codex", "model": "gpt-5"},
        ResilienceConfig(
            codex_timeout_seconds=60,
            codex_max_attempts=2,
            delivery_max_attempts=1,
            delivery_retry_delay_seconds=0.0,
        ),
    )
    child_env = analyzer._child_environment()
    assert child_env["HTTPS_PROXY"] == "http://proxy:8080"
    assert child_env["NO_PROXY"] == "localhost"


def test_artifacts_remain_writable_by_the_runtime_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    analyzer = _codex_analyzer({"binary": "codex", "model": "gpt-5"})
    artifact_dir = tmp_path / "extract-0000"
    artifact_dir.mkdir()
    artifact = artifact_dir / "input.json"
    artifact.write_text("{}", encoding="utf-8")
    modes: list[int] = []
    monkeypatch.setattr(os, "chmod", lambda _path, mode: modes.append(mode))

    analyzer._restrict(artifact_dir, directory=True)
    analyzer._restrict(artifact)

    assert modes == [0o770, 0o660]


@pytest.mark.asyncio
async def test_retry_backoff_between_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FlakyTransport:
        def __init__(self) -> None:
            self.calls = 0

        async def extract(self, call: ExtractionCall, artifacts: Path) -> dict[str, object]:
            self.calls += 1
            if self.calls == 1:
                raise AnalysisError("temporary transport failure")
            return {"accounts": []}

        async def synthesize(self, call, artifacts: Path) -> dict[str, object]:
            return {}

    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    transport = FlakyTransport()
    backend = RetryingAnalysisBackend(transport, attempts=2)

    payload = await backend.extract(
        ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path
    )

    assert payload == {"accounts": []}
    assert transport.calls == 2
    assert sleeps == [2.0]


@pytest.mark.asyncio
async def test_retry_policy_does_not_retry_non_retryable_error(tmp_path: Path) -> None:
    class InvalidOutputTransport:
        def __init__(self) -> None:
            self.calls = 0

        async def extract(self, call: ExtractionCall, artifacts: Path) -> dict[str, object]:
            self.calls += 1
            raise AnalysisError("invalid Codex result file", retryable=False)

        async def synthesize(self, call, artifacts: Path) -> dict[str, object]:
            return {}

    transport = InvalidOutputTransport()
    backend = RetryingAnalysisBackend(transport, attempts=3)

    with pytest.raises(AnalysisError, match="invalid Codex result file"):
        await backend.extract(
            ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path
        )
    assert transport.calls == 1


def test_schema_uses_profile_directory_when_configured() -> None:
    analyzer = CodexCliAnalyzer(
        {"binary": "codex", "model": "gpt-5"},
        ResilienceConfig(
            codex_timeout_seconds=60,
            codex_max_attempts=2,
            delivery_max_attempts=1,
            delivery_retry_delay_seconds=0.0,
        ),
        platform="posix",
    )
    schema = analyzer._schema("synthesize", {7}, "config/profiles/mti/schemas")
    findings = schema["properties"]["findings"]["items"]
    assert "summary_components" in findings["properties"]


class _FakeCodexProcess:
    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode

    async def communicate(self) -> tuple[bytes, bytes]:
        return b"", b""

    def terminate(self) -> None: ...

    def kill(self) -> None: ...


class _TimedOutCodexProcess(_FakeCodexProcess):
    pid = 4242

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def communicate(self) -> tuple[bytes, bytes]:
        self.calls += 1
        if self.calls == 1:
            raise TimeoutError
        return b"", b""


def test_analyzer_telemetry_accumulates_launches_and_output_bytes(tmp_path: Path) -> None:
    analyzer = _codex_analyzer({"binary": "codex", "model": "gpt-5"})
    input_path = tmp_path / "input.json"
    rules_path = tmp_path / "rules.json"
    schema_path = tmp_path / "schema.json"
    result_path = tmp_path / "result.json"
    input_path.write_text("x" * 10, encoding="utf-8")
    rules_path.write_text("y" * 20, encoding="utf-8")
    schema_path.write_text("z" * 30, encoding="utf-8")
    result_path.write_text("{}", encoding="utf-8")

    analyzer._record_launch(input_path, rules_path, schema_path, 40)
    analyzer._record_launch(input_path, rules_path, schema_path, 40)
    analyzer._record_success(result_path)

    counters = analyzer.telemetry()
    assert counters["analysis_attempts"] == 2
    assert counters["prompt_bytes"] == 80
    assert counters["input_bytes"] == 20
    assert counters["rules_bytes"] == 40
    assert counters["schema_bytes"] == 60
    assert counters["codex_invocations"] == 1
    assert counters["bytes_out"] == 2


def _codex_analyzer(settings: dict) -> CodexCliAnalyzer:
    from mbi.configuration.models import ResilienceConfig

    return CodexCliAnalyzer(
        settings,
        ResilienceConfig(
            codex_timeout_seconds=60,
            codex_max_attempts=2,
            delivery_max_attempts=1,
            delivery_retry_delay_seconds=0.0,
        ),
        platform="posix",
    )


@pytest.mark.asyncio
async def test_nonzero_exit_keeps_stderr_tail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class FailingProcess(_FakeCodexProcess):
        async def communicate(self) -> tuple[bytes, bytes]:
            return b"", (b"prompt echo\n" * 1_000) + b"root-cause-at-end"

    async def fake_exec(*_args: str, **_kwargs: object) -> FailingProcess:
        return FailingProcess(1)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = _codex_analyzer({"binary": "codex", "model": "gpt-5.6-luna"})

    with pytest.raises(AnalysisError, match="root-cause-at-end"):
        await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)


@pytest.mark.asyncio
async def test_timeout_error_identifies_stage_model_and_input_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = _TimedOutCodexProcess()
    killed: list[tuple[int, signal.Signals]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _TimedOutCodexProcess:
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(signal, "SIGKILL", signal.SIGTERM, raising=False)
    monkeypatch.setattr(os, "killpg", lambda pid, sig: killed.append((pid, sig)), raising=False)
    analyzer = _codex_analyzer({"binary": "codex", "model": "gpt-5.6-luna"})

    with pytest.raises(AnalysisError, match=r"extract.*gpt-5.6-luna.*input_bytes="):
        await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)

    assert killed == [(4242, signal.SIGTERM)]
    assert process.calls == 2


@pytest.mark.asyncio
async def test_reasoning_effort_appends_config_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    async def fake_exec(*args: str, **kwargs: object) -> _FakeCodexProcess:
        seen["args"] = args
        argv = list(args)
        result_path = Path(argv[argv.index("--output-last-message") + 1])
        result_path.write_text('{"accounts": []}', encoding="utf-8")
        return _FakeCodexProcess(0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = _codex_analyzer(
        {"binary": "codex", "model": "gpt-5.6-luna", "reasoning_effort": "high"}
    )

    await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)

    argv = list(seen["args"])
    assert "--config" in argv
    assert 'model_reasoning_effort="high"' in argv


@pytest.mark.asyncio
async def test_reasoning_effort_omitted_when_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    async def fake_exec(*args: str, **kwargs: object) -> _FakeCodexProcess:
        seen["args"] = args
        argv = list(args)
        result_path = Path(argv[argv.index("--output-last-message") + 1])
        result_path.write_text('{"accounts": []}', encoding="utf-8")
        return _FakeCodexProcess(0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = _codex_analyzer({"binary": "codex", "model": "gpt-5.6-luna"})

    await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)

    assert "--config" not in list(seen["args"])


def test_reasoning_effort_rejects_unknown_value() -> None:
    from mbi.errors import ConfigError

    with pytest.raises(ConfigError, match="invalid codex reasoning_effort"):
        _codex_analyzer({"binary": "codex", "model": "gpt-5.6-luna", "reasoning_effort": "ultra"})


@pytest.mark.asyncio
async def test_codex_streams_prompt_via_stdin_avoiding_long_argv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    class StreamCapturingProcess(_FakeCodexProcess):
        async def communicate(self, *args: object, **kwargs: object) -> tuple[bytes, bytes]:
            seen["input"] = kwargs.get("input")
            return b"", b""

    async def fake_exec(*args: str, **kwargs: object) -> StreamCapturingProcess:
        seen["args"] = args
        seen["stdin"] = kwargs.get("stdin")
        argv = list(args)
        result_path = Path(argv[argv.index("--output-last-message") + 1])
        result_path.write_text('{"accounts": []}', encoding="utf-8")
        return StreamCapturingProcess(0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = _codex_analyzer({"binary": "codex", "model": "gpt-5.6-luna"})

    await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)

    argv = list(seen["args"])
    assert argv[-1] == "-"
    assert seen["stdin"] == asyncio.subprocess.PIPE
    assert isinstance(seen["input"], bytes)
    assert b"input.json" in seen["input"]


def test_codex_account_map_includes_all_properties_in_required() -> None:
    from mbi.adapters.analysis.codex import _account_map

    account = {
        "type": "object",
        "additionalProperties": False,
        "required": ["message_id", "disposition"],
        "properties": {
            "message_id": {"type": "integer"},
            "disposition": {"type": "string"},
            "identity_by_rule": {"type": "object"},
            "observation": {"type": "object"},
        },
    }
    mapped = _account_map(account, {123}, "disposition", ("matched", "excluded"))
    item_schema = mapped["properties"]["123"]
    assert set(item_schema["properties"].keys()) == set(item_schema["required"])
    assert item_schema["properties"]["identity_by_rule"]["type"] == "array"
    assert item_schema["properties"]["identity_by_rule"]["items"]["additionalProperties"] is False


def test_codex_normalize_extraction_converts_identity_by_rule_array() -> None:
    from mbi.adapters.analysis.codex import CodexCliAnalyzer

    payload = {
        "accounts": [
            {
                "message_id": 123,
                "disposition": "matched",
                "matched_rule_ids": ["novel-malware"],
                "identity_by_rule": [
                    {"rule_id": "novel-malware", "key": "malware", "value": "MovieReaper"}
                ],
            }
        ]
    }
    normalized = CodexCliAnalyzer._normalize_extraction(payload)
    assert normalized["accounts"][0]["identity_by_rule"] == {
        "novel-malware": {"malware": "MovieReaper"}
    }



