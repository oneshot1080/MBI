from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest

from mti_digest.errors import AnalysisError, DeliveryError, DigestError, SourceError, StateError, ValidationError
from mti_digest.models import (
    AppConfig,
    BatchConfig,
    CodexConfig,
    MessageRecord,
    ReportConfig,
    SynthesisResult,
    TelegramConfig,
)
from mti_digest.report import RenderedReport
from mti_digest.state import PipelineState, StateDurabilityError, StateStore


def message(message_id: int) -> MessageRecord:
    return MessageRecord(
        id=message_id,
        timestamp=datetime(2026, 7, 20, 8, tzinfo=UTC),
        text=f"message {message_id}",
        url=f"https://t.me/mti/{message_id}",
        media_type=None,
        reply_to_id=None,
        forwarded_from=None,
    )


def config() -> AppConfig:
    return AppConfig(
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        telegram=TelegramConfig(1, "hash", Path("telegram.session"), "mti", "token", -100),
        batch=BatchConfig(10, 10_000),
        codex=CodexConfig(Path("codex"), "gpt-5.6-luna", 60, 1),
        report=ReportConfig(30),
        rules=(),
        rules_hash="rules-hash",
        catalogs={},
        priorities={"critical": 0, "high": 1, "medium": 2, "low": 3},
        evidence_policy={},
    )


@dataclass
class Deps:
    source: Mock
    state: Mock
    codex: Mock
    publisher: Mock
    render: Mock


@pytest.fixture
def deps(tmp_path) -> Deps:
    source = Mock()
    source.fetch_after = AsyncMock(return_value=())
    source.latest_message_id = AsyncMock(return_value=99)
    state = Mock()
    state.state_dir = tmp_path / "state"
    state.load_required.return_value = PipelineState(10, datetime(2026, 7, 20, tzinfo=UTC))
    state.load.return_value = state.load_required.return_value
    codex = Mock()
    codex.extract = AsyncMock(return_value=SimpleNamespace(content="{}"))
    codex.synthesize = AsyncMock(return_value=SynthesisResult((), "No findings"))
    publisher = Mock()
    publisher.send_summary = AsyncMock(return_value=101)
    publisher.send_document = AsyncMock(return_value=102)
    render = Mock(return_value=RenderedReport("summary", "# report\n", "digest.md", "run"))
    return Deps(source, state, codex, publisher, render)


def pipeline(deps: Deps, tmp_path):
    from mti_digest.pipeline import DigestPipeline

    return DigestPipeline(
        config(), deps.source, deps.state, deps.codex, deps.publisher,
        report_renderer=deps.render,
        report_dir=tmp_path / "reports",
        clock=lambda: datetime(2026, 7, 20, 8, tzinfo=UTC),
        lock_factory=lambda _path: nullcontext(),
    )


@pytest.mark.asyncio
async def test_bootstrap_uses_latest_message_as_silent_checkpoint(deps, tmp_path):
    deps.state.load.return_value = None

    state = await pipeline(deps, tmp_path).bootstrap()

    assert state == deps.state.bootstrap.return_value
    deps.source.latest_message_id.assert_awaited_once()
    deps.state.bootstrap.assert_called_once_with(99)
    deps.publisher.send_summary.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_new_messages_is_silent_and_does_not_commit(deps, tmp_path):
    outcome = await pipeline(deps, tmp_path).run()

    assert outcome.status == "no_new_messages"
    deps.codex.extract.assert_not_awaited()
    deps.publisher.send_summary.assert_not_awaited()
    deps.state.commit.assert_not_called()
    assert [call.args[0].status for call in deps.state.write_manifest.call_args_list] == ["started", "no_new_messages"]


@pytest.mark.asyncio
async def test_checkpoint_commits_only_after_both_outputs(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11), message(12))

    outcome = await pipeline(deps, tmp_path).run()

    assert outcome.status == "delivered"
    deps.publisher.send_summary.assert_awaited_once()
    deps.publisher.send_document.assert_awaited_once()
    deps.state.commit.assert_called_once_with(12)
    statuses = [
        call.args[0].status for call in deps.state.write_manifest.call_args_list
        if call.args[0].message_count
    ]
    assert statuses == ["started", "analyzed", "rendered", "summary_sent", "delivered", "committed"]
    manifest = deps.state.write_manifest.call_args_list[-1].args[0]
    assert (manifest.message_id_min, manifest.message_id_max, manifest.chunk_count) == (11, 12, 1)
    assert manifest.artifact_id == "digest.md"
    assert (manifest.delivery_state, manifest.summary_message_id, manifest.document_message_id) == ("delivered", 101, 102)
    assert manifest.error_category is None


@pytest.mark.asyncio
async def test_pipeline_uses_analyzer_processed_and_excluded_accounting_in_report(deps, tmp_path):
    from mti_digest.models import SynthesisResult
    deps.source.fetch_after.return_value = (message(11), message(12))
    deps.codex.synthesize.return_value = SynthesisResult((), "No findings", processed_message_ids=(11,), excluded_message_ids=(12,))

    await pipeline(deps, tmp_path).run(dry_run=True)

    context = deps.render.call_args.args[1]
    assert context.processed_ids == (11,)
    assert context.excluded_ids == (12,)
    assert context.read_ids == (11, 12)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["source", "codex", "validation", "render", "publish"])
async def test_failure_never_advances_checkpoint(deps, tmp_path, failure):
    deps.source.fetch_after.return_value = (message(11),)
    failures = {
        "source": (deps.source.fetch_after, SourceError("source")),
        "codex": (deps.codex.extract, AnalysisError("codex")),
        "validation": (deps.codex.synthesize, ValidationError("validation")),
        "render": (deps.render, ValueError("render")),
        "publish": (deps.publisher.send_document, DeliveryError("publish")),
    }
    target, error = failures[failure]
    if isinstance(target, AsyncMock):
        target.side_effect = error
    else:
        target.side_effect = error

    with pytest.raises(DigestError):
        await pipeline(deps, tmp_path).run()

    deps.state.commit.assert_not_called()
    expected_status = "summary_sent" if failure == "publish" else "failed"
    assert deps.state.write_manifest.call_args_list[-1].args[0].status == expected_status


@pytest.mark.asyncio
async def test_commit_failure_after_delivery_marks_manifest_for_duplicate_retry(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11),)
    deps.state.commit.side_effect = StateDurabilityError("uncertain")

    with pytest.raises(StateDurabilityError):
        await pipeline(deps, tmp_path).run()

    deps.publisher.send_document.assert_awaited_once()
    assert deps.state.write_manifest.call_args_list[-1].args[0].status == "delivered_uncommitted"


@pytest.mark.asyncio
async def test_document_failure_preserves_summary_sent_for_duplicate_safe_retry(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11),)
    deps.publisher.send_document.side_effect = DeliveryError("document")

    with pytest.raises(DeliveryError):
        await pipeline(deps, tmp_path).run()

    deps.state.commit.assert_not_called()
    assert deps.state.write_manifest.call_args_list[-1].args[0].status == "summary_sent"


@pytest.mark.asyncio
async def test_internal_failure_records_only_safe_exception_class(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11),)
    deps.publisher.send_document.side_effect = TypeError("bot-token=secret-value")

    with pytest.raises(DigestError, match="TypeError"):
        await pipeline(deps, tmp_path).run()

    manifest = deps.state.write_manifest.call_args_list[-1].args[0]
    assert manifest.status == "summary_sent"
    assert manifest.error_category == "internal"
    assert manifest.error_detail == "TypeError"
    assert "secret-value" not in manifest.error_detail


@pytest.mark.asyncio
async def test_post_delivery_manifest_failure_is_never_reclassified_as_failed(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11),)
    deps.state.write_manifest.side_effect = [None, None, None, None, None, StateError("manifest"), None]

    with pytest.raises(StateError):
        await pipeline(deps, tmp_path).run()

    deps.state.commit.assert_not_called()
    assert deps.state.write_manifest.call_args_list[-1].args[0].status == "delivered_uncommitted"


@pytest.mark.asyncio
async def test_committed_checkpoint_is_never_reclassified_as_delivery_uncertain(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11),)
    state = StateStore(tmp_path / "durable-state")
    state.bootstrap(10)
    original_write_manifest = state.write_manifest
    seen_statuses = []

    def fail_committed_manifest(manifest):
        seen_statuses.append(manifest.status)
        if manifest.status == "committed":
            raise StateError("committed manifest failed")
        original_write_manifest(manifest)

    state.write_manifest = fail_committed_manifest
    deps.state = state

    with pytest.raises(StateError, match="committed manifest failed"):
        await pipeline(deps, tmp_path).run()

    assert state.load_required().last_processed_message_id == 11
    assert "delivered_uncommitted" not in seen_statuses
    assert seen_statuses[-1] == "committed"


@pytest.mark.asyncio
async def test_same_batch_and_rules_reuse_stable_run_id_after_commit_failure(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11), message(12))
    deps.state.commit.side_effect = StateError("commit")

    with pytest.raises(StateError):
        await pipeline(deps, tmp_path).run()
    first_run_id = deps.state.write_manifest.call_args_list[-1].args[0].run_id

    deps.state.write_manifest.reset_mock()
    deps.state.commit.side_effect = None
    outcome = await pipeline(deps, tmp_path).run()

    assert outcome.run_id == first_run_id


@pytest.mark.asyncio
async def test_successful_commit_cleans_old_report_and_run_artifacts_only(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11),)
    reports = tmp_path / "reports"
    old_report = reports / "old.md"
    old_run = reports / ".runs" / "old"
    old_run.mkdir(parents=True)
    old_report.parent.mkdir(parents=True, exist_ok=True)
    old_report.write_text("old", encoding="utf-8")
    (old_run / "artifact.json").write_text("old", encoding="utf-8")
    old_time = (datetime(2026, 7, 20, 8, tzinfo=UTC) - timedelta(days=31)).timestamp()
    os.utime(old_report, (old_time, old_time))
    os.utime(old_run, (old_time, old_time))

    await pipeline(deps, tmp_path).run()

    assert not old_report.exists()
    assert not old_run.exists()


@pytest.mark.asyncio
async def test_any_commit_failure_after_delivery_keeps_delivered_uncommitted_status(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11),)
    deps.state.commit.side_effect = StateError("commit failed")

    with pytest.raises(StateError):
        await pipeline(deps, tmp_path).run()

    assert deps.state.write_manifest.call_args_list[-1].args[0].status == "delivered_uncommitted"


@pytest.mark.asyncio
async def test_dry_run_analyzes_and_writes_report_without_delivery_or_commit(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11),)

    outcome = await pipeline(deps, tmp_path).run(dry_run=True)

    assert outcome.status == "dry_run"
    assert outcome.report_path is not None and outcome.report_path.read_text(encoding="utf-8") == "# report\n"
    deps.publisher.send_summary.assert_not_awaited()
    deps.state.commit.assert_not_called()
    assert deps.state.write_manifest.call_args_list[-1].args[0].status == "dry_run"
