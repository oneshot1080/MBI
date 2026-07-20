from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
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
from mti_digest.state import PipelineState, StateDurabilityError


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
        codex=CodexConfig(Path("codex"), 60, 1),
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
    publisher.publish = AsyncMock()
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
    deps.publisher.publish.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_new_messages_is_silent_and_does_not_commit(deps, tmp_path):
    outcome = await pipeline(deps, tmp_path).run()

    assert outcome.status == "no_new_messages"
    deps.codex.extract.assert_not_awaited()
    deps.publisher.publish.assert_not_awaited()
    deps.state.commit.assert_not_called()
    assert [call.args[0].status for call in deps.state.write_manifest.call_args_list] == ["started", "no_new_messages"]


@pytest.mark.asyncio
async def test_checkpoint_commits_only_after_both_outputs(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11), message(12))

    outcome = await pipeline(deps, tmp_path).run()

    assert outcome.status == "delivered"
    assert deps.publisher.publish.await_count == 1
    deps.state.commit.assert_called_once_with(12)
    statuses = [call.args[0].status for call in deps.state.write_manifest.call_args_list]
    assert statuses == ["started", "analyzed", "rendered", "delivered", "committed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["source", "codex", "validation", "render", "publish"])
async def test_failure_never_advances_checkpoint(deps, tmp_path, failure):
    deps.source.fetch_after.return_value = (message(11),)
    failures = {
        "source": (deps.source.fetch_after, SourceError("source")),
        "codex": (deps.codex.extract, AnalysisError("codex")),
        "validation": (deps.codex.synthesize, ValidationError("validation")),
        "render": (deps.render, ValueError("render")),
        "publish": (deps.publisher.publish, DeliveryError("publish")),
    }
    target, error = failures[failure]
    if isinstance(target, AsyncMock):
        target.side_effect = error
    else:
        target.side_effect = error

    with pytest.raises(DigestError):
        await pipeline(deps, tmp_path).run()

    deps.state.commit.assert_not_called()
    assert deps.state.write_manifest.call_args_list[-1].args[0].status == "failed"


@pytest.mark.asyncio
async def test_commit_failure_after_delivery_marks_manifest_for_duplicate_retry(deps, tmp_path):
    deps.source.fetch_after.return_value = (message(11),)
    deps.state.commit.side_effect = StateDurabilityError("uncertain")

    with pytest.raises(StateDurabilityError):
        await pipeline(deps, tmp_path).run()

    deps.publisher.publish.assert_awaited_once()
    assert deps.state.write_manifest.call_args_list[-1].args[0].status == "delivered_uncommitted"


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
    deps.publisher.publish.assert_not_awaited()
    deps.state.commit.assert_not_called()
    assert deps.state.write_manifest.call_args_list[-1].args[0].status == "dry_run"
