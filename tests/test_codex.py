from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from mti_digest.chunking import MessageChunk
from mti_digest import codex
from mti_digest.codex import CodexRunner
from mti_digest.errors import AnalysisError
from mti_digest.models import (
    AppConfig,
    BatchConfig,
    CodexConfig,
    MessageRecord,
    ReportConfig,
    RuleDefinition,
    TelegramConfig,
)


class FakeProcess:
    def __init__(self, *, stdout: bytes = b"", stderr: bytes = b"", returncode: int = 0) -> None:
        self._output = (stdout, stderr)
        self.returncode = returncode
        self.terminated = False
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._output

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True


def config(*, attempts: int = 2, timeout: int = 1) -> AppConfig:
    rule = RuleDefinition("vulnerability-high", True, "high", "Relevant vulnerability", {})
    return AppConfig(
        profile_id="test",
        timezone=UTC,
        telegram=TelegramConfig(1, "api-hash", Path("session"), "source", "bot-token", 2),
        batch=BatchConfig(10, 1000),
        codex=CodexConfig(Path("/usr/local/bin/codex"), "gpt-5.6-luna", timeout, attempts),
        report=ReportConfig(1),
        rules=(rule,),
        rules_hash="hash",
    )


def input_path(tmp_path: Path) -> Path:
    path = tmp_path / "input.json"
    path.write_text("{}", encoding="utf-8")
    return path


def schema_path(tmp_path: Path) -> Path:
    path = tmp_path / "schema.json"
    path.write_text("{}", encoding="utf-8")
    return path


def successful_process() -> FakeProcess:
    return FakeProcess()


def posix_runner(*args, **kwargs) -> CodexRunner:
    """Exercise Linux-only production behavior through the explicit platform seam."""
    return CodexRunner(*args, platform="posix", **kwargs)


@pytest.mark.asyncio
async def test_codex_command_is_noninteractive_and_isolated(tmp_path: Path):
    process = FakeProcess()
    runner = posix_runner(config(), subprocess_factory=AsyncMock(return_value=process))

    await runner._invoke("extract", input_path(tmp_path), schema_path(tmp_path), tmp_path)

    command = runner.subprocess_factory.await_args.args
    assert command[:2] == ("/usr/local/bin/codex", "exec")
    for flag in ("--ephemeral", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules"):
        assert flag in command
    assert command[command.index("--model") + 1] == "gpt-5.6-luna"
    assert command[command.index("--sandbox") + 1] == "read-only"
    assert "--ask-for-approval" not in command
    assert runner.subprocess_factory.await_args.kwargs["stdin"] is asyncio.subprocess.DEVNULL
    assert runner.subprocess_factory.await_args.kwargs["start_new_session"] is True


@pytest.mark.asyncio
async def test_codex_environment_excludes_telegram_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MTI_BOT_TOKEN", "do-not-leak")
    monkeypatch.setenv("PATH", "/safe/bin")
    runner = posix_runner(config(), subprocess_factory=AsyncMock(return_value=successful_process()))

    await runner._invoke("extract", input_path(tmp_path), schema_path(tmp_path), tmp_path)

    env = runner.subprocess_factory.await_args.kwargs["env"]
    assert env == {"PATH": "/safe/bin", "RUST_LOG": "error"}
    assert "MTI_BOT_TOKEN" not in env


@pytest.mark.asyncio
async def test_nonzero_exit_retries_twice_and_redacts_truncated_stderr(tmp_path: Path):
    secret = "bot-token"
    process = FakeProcess(stderr=(secret + "\n" + "x" * 5000).encode(), returncode=9)
    factory = AsyncMock(side_effect=[process, process])
    runner = posix_runner(config(), subprocess_factory=factory)

    with pytest.raises(AnalysisError) as error:
        await runner._invoke("extract", input_path(tmp_path), schema_path(tmp_path), tmp_path)

    assert factory.await_count == 2
    assert secret not in str(error.value)
    assert "[REDACTED]" in str(error.value)
    assert len(str(error.value)) < 2500


@pytest.mark.asyncio
async def test_invalid_result_file_retries_exactly_twice(tmp_path: Path):
    process = FakeProcess()
    runner = posix_runner(config(), subprocess_factory=AsyncMock(side_effect=[process, process]))
    chunk = MessageChunk.from_messages(
        [MessageRecord(7, datetime(2026, 1, 1, tzinfo=UTC), "Evidence", None, None, None, None)]
    )

    with pytest.raises(AnalysisError, match="invalid Codex result"):
        await runner.extract(chunk, {"rules": [{"id": "vulnerability-high"}]}, tmp_path / "run")

    assert runner.subprocess_factory.await_count == 2


@pytest.mark.asyncio
async def test_timeout_terminates_process_group_and_retries_twice(tmp_path: Path):
    class HangingProcess(FakeProcess):
        async def communicate(self) -> tuple[bytes, bytes]:
            await asyncio.sleep(10)
            return self._output

    process = HangingProcess()
    runner = posix_runner(config(timeout=1), subprocess_factory=AsyncMock(side_effect=[process, process]))

    with pytest.raises(AnalysisError, match="timed out"):
        await runner._invoke("extract", input_path(tmp_path), schema_path(tmp_path), tmp_path)

    assert runner.subprocess_factory.await_count == 2
    assert process.terminated


@pytest.mark.asyncio
async def test_timeout_waits_for_process_after_killing_it(tmp_path: Path):
    class StubbornProcess(FakeProcess):
        def __init__(self) -> None:
            super().__init__()
            self.wait_calls = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            await asyncio.sleep(10)
            return self._output

        async def wait(self) -> None:
            self.wait_calls += 1
            if not self.killed:
                await asyncio.sleep(10)

    processes = [StubbornProcess(), StubbornProcess()]
    runner = posix_runner(config(timeout=1), subprocess_factory=AsyncMock(side_effect=processes))

    with pytest.raises(AnalysisError, match="timed out"):
        await runner._invoke("extract", input_path(tmp_path), schema_path(tmp_path), tmp_path)

    assert all(process.killed for process in processes)
    assert sum(process.wait_calls for process in processes) == 4


@pytest.mark.asyncio
async def test_extract_writes_secret_free_inputs_and_validates_result(tmp_path: Path):
    chunk = MessageChunk.from_messages(
        [MessageRecord(7, datetime(2026, 1, 1, tzinfo=UTC), "Evidence", None, None, None, None)]
    )
    process = FakeProcess()
    runner = posix_runner(config(), subprocess_factory=AsyncMock(return_value=process))

    async def write_result(*args, **kwargs):
        result_path = Path(args[args.index("--output-last-message") + 1])
        result_path.write_text(json.dumps({"accounts": [{"message_id": 7, "disposition": "excluded", "matched_rule_ids": [], "evidence": ["No rule match."]}]}), encoding="utf-8")
        return process

    runner.subprocess_factory.side_effect = write_result
    result = await runner.extract(chunk, {"rules": [{"id": "vulnerability-high"}]}, tmp_path / "run")

    assert result.message_ids == (7,)
    assert (tmp_path / "run" / "rules.json").read_text(encoding="utf-8") == '{"rules":[{"id":"vulnerability-high"}]}'


@pytest.mark.asyncio
async def test_extract_generates_schema_that_requires_every_chunk_message_id(tmp_path: Path):
    process = FakeProcess()
    runner = posix_runner(config(), subprocess_factory=AsyncMock(return_value=process))
    message_ids = (7, 8, 9, 10)
    chunk = MessageChunk.from_messages(
        [MessageRecord(message_id, datetime(2026, 1, 1, tzinfo=UTC), "Evidence", None, None, None, None) for message_id in message_ids]
    )

    async def write_result(*args, **kwargs):
        schema_path = Path(args[args.index("--output-schema") + 1])
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        accounts = schema["properties"]["accounts"]
        assert accounts["type"] == "object"
        assert accounts["required"] == [str(message_id) for message_id in message_ids]
        assert accounts["additionalProperties"] is False
        for message_id in message_ids:
            assert accounts["properties"][str(message_id)]["properties"]["message_id"] == {
                "type": "integer", "const": message_id,
            }

        result_path = Path(args[args.index("--output-last-message") + 1])
        result_path.write_text(json.dumps({"accounts": {
            str(message_id): {"message_id": message_id, "disposition": "excluded", "matched_rule_ids": [], "evidence": ["No rule match."]}
            for message_id in message_ids
        }}), encoding="utf-8")
        return process

    runner.subprocess_factory.side_effect = write_result

    result = await runner.extract(chunk, {"rules": [{"id": "vulnerability-high"}]}, tmp_path / "run")

    assert result.message_ids == message_ids


def test_schema_selection_explicitly_maps_both_stages(tmp_path: Path):
    runner = posix_runner(config())

    extract = runner._prepare_run(tmp_path / "extract", "extract", {})["schema"]
    synthesize = runner._prepare_run(tmp_path / "synthesize", "synthesize", {})["schema"]
    assert extract.name == synthesize.name == "output.schema.json"
    assert extract.parent == tmp_path / "extract"
    assert json.loads(extract.read_text(encoding="utf-8"))["$id"] == "mti-digest/extraction/v1"
    assert json.loads(synthesize.read_text(encoding="utf-8"))["$id"] == "mti-digest/synthesis/v1"


@pytest.mark.asyncio
async def test_synthesize_supplies_source_links_and_rejects_mismatched_result_link(tmp_path: Path):
    process = FakeProcess()
    runner = posix_runner(config(), subprocess_factory=AsyncMock(return_value=process))
    source_links = {7: "https://t.me/example/7"}

    async def write_result(*args, **kwargs):
        command = args
        result_path = Path(command[command.index("--output-last-message") + 1])
        result_path.write_text(
            json.dumps(
                {
                    "contract_version": "v1", "processed_message_ids": [7], "excluded_message_ids": [], "duplicate_groups": [],
                    "overview": "One item.",
                        "findings": [{"rule_id": "vulnerability-high", "matched_rule_ids": ["vulnerability-high"], "priority": "high", "confidence": 0.8, "summary": "A match.", "evidence": ["Evidence"], "uncertainty": [], "recommended_actions": [], "cves": [], "cvss": [], "exploitation_status": None, "affected_products": [], "platforms": [], "regions": [], "targets": [], "malware_or_actor": [], "source_refs": [{"message_id": 7, "link": "https://forged.example/7"}]}],
                    "counts": {"processed": 1, "excluded": 0, "duplicates": 0, "findings": 1},
                }
            ), encoding="utf-8"
        )
        return process

    runner.subprocess_factory.side_effect = write_result
    with pytest.raises(AnalysisError, match="source link does not match message 7"):
        await runner.synthesize([], {"rules": [{"id": "vulnerability-high"}]}, {7}, tmp_path / "run", source_links=source_links)

    input_payload = json.loads((tmp_path / "run" / "input.json").read_text(encoding="utf-8"))
    assert input_payload["source_links"] == {"7": "https://t.me/example/7"}
    assert runner.subprocess_factory.await_count == 2


@pytest.mark.asyncio
async def test_synthesize_generates_schema_that_requires_every_message_id(tmp_path: Path):
    process = FakeProcess()
    runner = posix_runner(config(), subprocess_factory=AsyncMock(return_value=process))
    message_ids = {7, 8}

    async def write_result(*args, **kwargs):
        schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text(encoding="utf-8"))
        accounting = schema["properties"]["message_accounts"]
        assert accounting["required"] == ["7", "8"]
        assert accounting["properties"]["7"]["properties"]["message_id"] == {"type": "integer", "const": 7}
        result_path = Path(args[args.index("--output-last-message") + 1])
        result_path.write_text(json.dumps({
            "contract_version": "v1", "message_accounts": {
                "7": {"message_id": 7, "disposition": "processed"},
                "8": {"message_id": 8, "disposition": "excluded"},
            }, "duplicate_groups": [], "overview": "Two items.", "findings": [],
            "counts": {"processed": 1, "excluded": 1, "duplicates": 0, "findings": 0},
        }), encoding="utf-8")
        return process

    runner.subprocess_factory.side_effect = write_result
    result = await runner.synthesize([], {"rules": [{"id": "vulnerability-high"}]}, message_ids, tmp_path / "run", source_links={7: None, 8: None})
    assert result.processed_message_ids == (7,)
    assert result.excluded_message_ids == (8,)


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits are not an enforceable invariant on Windows")
def test_posix_permission_failure_surfaces_analysis_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    runner = posix_runner(config())
    monkeypatch.setattr(codex.os, "chmod", lambda *_: (_ for _ in ()).throw(OSError("denied")))

    with pytest.raises(AnalysisError, match="restrict permissions"):
        runner._restrict_file(tmp_path / "file.json")


@pytest.mark.asyncio
async def test_windows_platform_fails_closed_before_creating_run_artifacts(tmp_path: Path):
    runner = CodexRunner(config(), platform="nt")
    chunk = MessageChunk.from_messages(
        [MessageRecord(7, datetime(2026, 1, 1, tzinfo=UTC), "Evidence", None, None, None, None)]
    )

    with pytest.raises(AnalysisError, match="requires POSIX permission enforcement"):
        await runner.extract(chunk, {"rules": []}, tmp_path / "run")

    assert not (tmp_path / "run").exists()
