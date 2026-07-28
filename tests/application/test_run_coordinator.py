from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from mti_digest.application.process_messages import ProcessMessagesUseCase
from mti_digest.application.run_coordinator import DigestRunCoordinator
from mti_digest.domain.models import Checkpoint
from mti_digest.models import MessageRecord


def message(message_id: int) -> MessageRecord:
    return MessageRecord(message_id, datetime(2026, 7, 20, tzinfo=UTC), "text", None, None, None, None)


def coordinator(tmp_path: Path, *, messages=(), processor=None):
    source = Mock()
    source.fetch_after = AsyncMock(return_value=messages)
    checkpoint = Mock()
    checkpoint.load_required.return_value = Checkpoint(10)
    manifests = Mock()
    processor = processor or ProcessMessagesUseCase(
        analyze=AsyncMock(return_value=SimpleNamespace()),
        render=lambda _analysis, _messages: SimpleNamespace(summary="s", markdown="# report", filename="report.md", run_id="run"),
        write_report=lambda _report: tmp_path / "report.md",
        publish=AsyncMock(return_value=SimpleNamespace(external_id="delivery")),
        commit_checkpoint=Mock(),
    )
    return DigestRunCoordinator(
        source, checkpoint, manifests, processor,
        lock_factory=lambda _path: nullcontext(), lock_path=tmp_path / "run.lock", rules_hash="rules",
        clock=lambda: datetime(2026, 7, 20, 8, tzinfo=UTC),
    ), source, checkpoint, manifests


@pytest.mark.asyncio
async def test_empty_run_records_no_new_messages(tmp_path: Path) -> None:
    runner, _source, _checkpoint, manifests = coordinator(tmp_path)

    result = await runner.run()

    assert result.status == "no_new_messages"
    assert manifests.write_manifest.call_count == 2
    assert manifests.write_manifest.call_args.args[0].status == "no_new_messages"


@pytest.mark.asyncio
async def test_successful_run_commits_after_processor(tmp_path: Path) -> None:
    runner, _source, checkpoint, manifests = coordinator(tmp_path, messages=(message(11), message(12)))

    result = await runner.run()

    assert result.status == "delivered"
    assert result.checkpoint == 12
    assert manifests.write_manifest.call_args.args[0].status == "committed"


@pytest.mark.asyncio
async def test_processor_failure_records_failed_run(tmp_path: Path) -> None:
    processor = Mock()
    processor.execute = AsyncMock(side_effect=RuntimeError("analysis failed"))
    runner, _source, _checkpoint, manifests = coordinator(tmp_path, messages=(message(11),), processor=processor)

    with pytest.raises(RuntimeError, match="analysis failed"):
        await runner.run()

    assert manifests.write_manifest.call_args.args[0].status == "failed"


@pytest.mark.asyncio
async def test_commit_failure_after_delivery_records_delivered_uncommitted(tmp_path: Path) -> None:
    processor = ProcessMessagesUseCase(
        analyze=AsyncMock(return_value=SimpleNamespace()),
        render=lambda _analysis, _messages: SimpleNamespace(summary="s", markdown="# report", filename="report.md", run_id="run"),
        write_report=lambda _report: tmp_path / "report.md",
        publish=AsyncMock(return_value=SimpleNamespace(external_id="delivery")),
        commit_checkpoint=Mock(side_effect=RuntimeError("commit failed")),
    )
    runner, _source, _checkpoint, manifests = coordinator(tmp_path, messages=(message(11),), processor=processor)

    with pytest.raises(RuntimeError, match="commit failed"):
        await runner.run()

    assert manifests.write_manifest.call_args.args[0].status == "delivered_uncommitted"
