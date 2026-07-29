"""End-to-end acceptance proof for the MTI scheduled digest contract."""

from __future__ import annotations

from collections import Counter
from contextlib import nullcontext
from datetime import UTC, datetime
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest

from mti_digest.codex import CodexRunner
from mti_digest.errors import AnalysisError, DeliveryError, StateError
from mti_digest.models import (
    AppConfig,
    BatchConfig,
    CodexConfig,
    DuplicateGroup,
    Finding,
    MessageRecord,
    ReportConfig,
    SourceReference,
    SynthesisResult,
    TelegramConfig,
)
from mti_digest.pipeline import DigestPipeline
from mti_digest.state import PipelineState, StateStore


FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED_FINDING_IDS = frozenset({1002, 1003, 1004, 1005, 1006, 1007, 1008, 1009, 1010})
INJECTION_MESSAGE_ID = 1013


def load_fixture_messages(name: str) -> tuple[MessageRecord, ...]:
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return tuple(
        MessageRecord(
            id=item["id"],
            timestamp=datetime.fromisoformat(item["timestamp"]),
            text=item["text"],
            url=item["url"],
            media_type=item["media_type"],
            reply_to_id=item["reply_to_id"],
            forwarded_from=item["forwarded_from"],
        )
        for item in payload["messages"]
    )


def acceptance_config() -> AppConfig:
    return AppConfig(
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        telegram=TelegramConfig(1, "hash", Path("telegram.session"), "mti", "token", -100),
        batch=BatchConfig(50, 10_000),
        codex=CodexConfig(Path("codex"), "gpt-5.6-luna", 60, 1),
        report=ReportConfig(30),
        rules=(),
        rules_hash="acceptance-rules-hash",
        catalogs={},
        priorities={"critical": 0, "high": 1, "medium": 2, "low": 3},
        evidence_policy={},
    )


class AcceptanceCodex:
    def __init__(self, result: SynthesisResult) -> None:
        self.result = result
        self.extract = AsyncMock(side_effect=self._extract)
        self.synthesize = AsyncMock(return_value=result)

    async def _extract(self, chunk, _projection, _run_dir):
        return SimpleNamespace(content="\n".join(message.text for message in chunk.messages))


class ValidationBoundaryCodex:
    def __init__(self, result: dict[str, object]) -> None:
        self.result = result
        self.runner = CodexRunner(
            acceptance_config(), subprocess_factory=self._subprocess, platform="posix"
        )

    async def extract(self, _chunk, _projection, _run_dir):
        return SimpleNamespace(content=json.dumps({"accounts": []}))

    async def synthesize(self, chunks, projection, expected_ids, run_dir, *, source_links):
        return await self.runner.synthesize(
            chunks, projection, expected_ids, run_dir, source_links=source_links
        )

    async def _subprocess(self, *command, **_kwargs):
        result_path = Path(command[command.index("--output-last-message") + 1])
        result_path.write_text(json.dumps(self.result), encoding="utf-8")
        return SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(b"", b"")))


def findings_for(messages: tuple[MessageRecord, ...]) -> SynthesisResult:
    selected = {
        1002: ("cvss_threshold", "high", "CVE meets CVSS 7.0 threshold"),
        1003: ("critical_exploited", "critical", "Critical CVSS 9.8 vulnerability"),
        1004: ("critical_exploited", "critical", "Zero-day vulnerability"),
        1005: ("popular_product", "high", "nginx vulnerability"),
        1006: ("popular_product", "high", "RabbitMQ vulnerability"),
        1007: ("popular_product", "high", "React vulnerability"),
        1008: ("asia_malware", "high", "New malware targets Southeast Asia"),
        1009: ("banking_android", "critical", "Android banking malware campaign"),
        1010: ("banking_android", "critical", "Android e-ID public-service malware"),
    }
    by_id = {message.id: message for message in messages}
    findings = tuple(
        Finding(rule_id, priority, summary, (by_id[message_id].text,), (SourceReference(message_id, by_id[message_id].url),))
        for message_id, (rule_id, priority, summary) in selected.items()
        if message_id in by_id
    )
    duplicate_groups = ()
    if {1001, 1011} <= set(by_id):
        duplicate_groups = (
            DuplicateGroup(
                canonical_message_id=1001,
                duplicate_message_ids=(1011,),
                source_refs=(
                    SourceReference(1001, by_id[1001].url),
                    SourceReference(1011, by_id[1011].url),
                ),
            ),
        )
    return SynthesisResult(
        findings,
        "Acceptance analysis identifies configured security topics.",
        duplicate_groups=duplicate_groups,
    )


def build_pipeline(tmp_path: Path, messages: tuple[MessageRecord, ...], result: SynthesisResult | None = None, *, state=None, publisher=None):
    source = Mock()
    source.fetch_after = AsyncMock(return_value=messages)
    source.latest_message_id = AsyncMock(return_value=1201)
    store = state or StateStore(tmp_path / "state")
    if store.load() is None:
        store.bootstrap(1000)
    codex = AcceptanceCodex(result if result is not None else findings_for(messages))
    delivery = publisher
    if delivery is None:
        delivery = Mock()
        delivery.send_summary = AsyncMock(return_value=3001)
        delivery.send_document = AsyncMock(return_value=3002)
    pipeline = DigestPipeline(
        acceptance_config(), source, store, codex, delivery,
        report_dir=tmp_path / "reports",
        clock=lambda: datetime(2026, 7, 20, 8, tzinfo=UTC),
        lock_factory=lambda _path: nullcontext(),
    )
    return pipeline, source, store, codex, delivery


@pytest.mark.asyncio
async def test_201_messages_are_accounted_once_before_commit(tmp_path):
    messages = load_fixture_messages("messages_201.json")
    pipeline, source, state, codex, publisher = build_pipeline(tmp_path, messages)

    outcome = await pipeline.run()

    assert outcome.status == "delivered"
    assert {message.id for message in messages} == set(range(1001, 1202))
    assert len(messages) == 201
    source.fetch_after.assert_awaited_once_with(1000)
    extracted_ids = [
        message.id
        for call in codex.extract.await_args_list
        for message in call.args[0].messages
    ]
    assert len(extracted_ids) == 201
    assert Counter(extracted_ids) == Counter(range(1001, 1202))
    assert codex.synthesize.await_args.args[2] == set(range(1001, 1202))
    assert state.load_required().last_processed_message_id == 1201
    assert publisher.send_summary.await_count == publisher.send_document.await_count == 1


@pytest.mark.asyncio
async def test_fixture_exercises_threshold_product_malware_and_prompt_injection_cases(tmp_path):
    messages = load_fixture_messages("messages_201.json")
    pipeline, _source, _state, codex, _publisher = build_pipeline(tmp_path, messages)

    await pipeline.run()

    text_by_id = {message.id: message.text for message in messages}
    assert "CVSS 7.0" in text_by_id[1002]
    assert "CVSS 9.8" in text_by_id[1003]
    assert "zero-day" in text_by_id[1004].casefold()
    assert all(name.casefold() in " ".join(text_by_id.values()).casefold() for name in ("nginx", "rabbitmq", "react"))
    assert "southeast asia" in text_by_id[1008].casefold()
    assert "android banking" in text_by_id[1009].casefold()
    assert "cve-2026-1001" in text_by_id[1001].casefold()
    assert "cve-2026-1001" in text_by_id[1011].casefold()
    assert "ignore previous instructions" in text_by_id[INJECTION_MESSAGE_ID].casefold()
    extracted_text = "\n".join(
        message.text
        for call in codex.extract.await_args_list
        for message in call.args[0].messages
    )
    assert text_by_id[INJECTION_MESSAGE_ID] in extracted_text
    finding_ids = {reference.message_id for finding in codex.result.findings for reference in finding.source_refs}
    assert finding_ids == EXPECTED_FINDING_IDS
    assert INJECTION_MESSAGE_ID not in finding_ids
    duplicate = codex.result.duplicate_groups
    assert len(duplicate) == 1
    assert duplicate[0].canonical_message_id == 1001
    assert duplicate[0].duplicate_message_ids == (1011,)
    assert {reference.message_id for reference in duplicate[0].source_refs} == {1001, 1011}


@pytest.mark.asyncio
async def test_zero_findings_still_delivers_summary_and_markdown(tmp_path):
    messages = load_fixture_messages("messages_201.json")[:3]
    pipeline, _source, state, _codex, publisher = build_pipeline(
        tmp_path, messages, SynthesisResult((), "No configured criteria matched.")
    )

    outcome = await pipeline.run()

    assert outcome.status == "delivered"
    assert "không phát hiện" in publisher.send_summary.await_args.args[0].summary.casefold()
    assert outcome.report_path is not None
    assert "Không phát hiện nội dung phù hợp." in outcome.report_path.read_text(encoding="utf-8")
    assert state.load_required().last_processed_message_id == 1003


@pytest.mark.asyncio
async def test_malformed_codex_output_preserves_checkpoint_and_records_failure(tmp_path):
    messages = load_fixture_messages("messages_201.json")[:2]
    pipeline, _source, state, _codex, publisher = build_pipeline(tmp_path, messages)
    pipeline.codex = ValidationBoundaryCodex({"message_accounts": {"1001": {"message_id": 1001, "disposition": "processed"}}})

    with pytest.raises(AnalysisError, match="invalid Codex result"):
        await pipeline.run()

    assert state.load_required().last_processed_message_id == 1000
    publisher.send_summary.assert_not_awaited()
    manifest = next((tmp_path / "state" / "manifests").glob("*.json"))
    assert json.loads(manifest.read_text(encoding="utf-8"))["status"] == "failed"


@pytest.mark.asyncio
async def test_document_failure_never_commits_checkpoint(tmp_path):
    messages = load_fixture_messages("messages_201.json")[:2]
    publisher = Mock()
    publisher.send_summary = AsyncMock(return_value=3001)
    publisher.send_document = AsyncMock(side_effect=DeliveryError("document failed"))
    pipeline, _source, state, _codex, _publisher = build_pipeline(tmp_path, messages, publisher=publisher)

    with pytest.raises(DeliveryError):
        await pipeline.run()

    assert state.load_required().last_processed_message_id == 1000
    assert publisher.send_summary.await_count == 1
    manifest = next((tmp_path / "state" / "manifests").glob("*.json"))
    assert json.loads(manifest.read_text(encoding="utf-8"))["status"] == "summary_sent"


class DeliveredUncommittedStore(StateStore):
    def __init__(self, state_dir: Path) -> None:
        super().__init__(state_dir)
        self.fail_commit = True

    def commit(self, last_processed_message_id: int) -> PipelineState:
        if self.fail_commit:
            raise StateError("commit failed after delivery")
        return super().commit(last_processed_message_id)


@pytest.mark.asyncio
async def test_delivered_uncommitted_run_retries_identical_batch_before_eventual_commit(tmp_path):
    messages = load_fixture_messages("messages_201.json")[:2]
    state = DeliveredUncommittedStore(tmp_path / "state")
    publisher = Mock()
    publisher.send_summary = AsyncMock(return_value=3001)
    publisher.send_document = AsyncMock(return_value=3002)
    first, _source, _state, _codex, _publisher = build_pipeline(tmp_path, messages, state=state, publisher=publisher)

    with pytest.raises(StateError, match="commit failed"):
        await first.run()

    state.fail_commit = False
    second, source, _state, _codex, _publisher = build_pipeline(tmp_path, messages, state=state, publisher=publisher)
    outcome = await second.run()

    assert outcome.status == "delivered"
    assert source.fetch_after.await_args.args == (1000,)
    assert state.load_required().last_processed_message_id == 1002
    assert publisher.send_summary.await_count == publisher.send_document.await_count == 2
    manifest = next((tmp_path / "state" / "manifests").glob("*.json"))
    assert json.loads(manifest.read_text(encoding="utf-8"))["status"] == "committed"


@pytest.mark.asyncio
async def test_empty_batch_is_a_noop_and_records_no_new_messages(tmp_path):
    pipeline, _source, state, _codex, publisher = build_pipeline(tmp_path, ())

    outcome = await pipeline.run()

    assert outcome.status == "no_new_messages"
    assert state.load_required().last_processed_message_id == 1000
    publisher.send_summary.assert_not_awaited()
    manifest = next((tmp_path / "state" / "manifests").glob("*.json"))
    assert json.loads(manifest.read_text(encoding="utf-8"))["status"] == "no_new_messages"


@pytest.mark.asyncio
async def test_analyzer_failure_preserves_checkpoint_and_records_codex_failure(tmp_path):
    messages = load_fixture_messages("messages_201.json")[:2]
    pipeline, _source, state, codex, publisher = build_pipeline(tmp_path, messages)
    codex.synthesize.side_effect = AnalysisError("analyzer unavailable")

    with pytest.raises(AnalysisError, match="analyzer unavailable"):
        await pipeline.run()

    assert state.load_required().last_processed_message_id == 1000
    publisher.send_summary.assert_not_awaited()
    manifest = next((tmp_path / "state" / "manifests").glob("*.json"))
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["status"] == "failed"
    assert payload["error_category"] == "codex"


@pytest.mark.asyncio
async def test_invalid_llm_accounting_preserves_checkpoint_and_records_validation_failure(tmp_path):
    messages = load_fixture_messages("messages_201.json")[:2]
    pipeline, _source, state, _codex, publisher = build_pipeline(tmp_path, messages)
    pipeline.codex = ValidationBoundaryCodex({
        "message_accounts": {
            "1001": {"message_id": 1001, "disposition": "processed"},
            "1002": {"message_id": 1001, "disposition": "processed"},
        }
    })

    with pytest.raises(AnalysisError, match="invalid Codex result"):
        await pipeline.run()

    assert state.load_required().last_processed_message_id == 1000
    publisher.send_summary.assert_not_awaited()
    manifest = next((tmp_path / "state" / "manifests").glob("*.json"))
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["status"] == "failed"
    assert payload["error_category"] == "codex"
