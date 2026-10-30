"""End-to-end behavior gates for the production digest contract."""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from mbi.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mbi.application.stages import MessageChunk
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    BatchWindow,
    Checkpoint,
    ChunkResult,
    DeliveryReceipt,
    Message,
    RenderedReport,
)


class State:
    def __init__(self, fail_once: bool = False) -> None:
        self.checkpoint = Checkpoint(1000)
        self.manifests = []
        self.events: list[str] = []
        self.fail_once = fail_once

    def load_required(self) -> Checkpoint:
        return self.checkpoint

    def load(self) -> Checkpoint:
        return self.checkpoint

    def bootstrap(self, latest_id: int) -> Checkpoint:
        self.checkpoint = Checkpoint(latest_id)
        return self.checkpoint

    def commit(self, checkpoint: Checkpoint) -> Checkpoint:
        self.events.append("commit")
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError("simulated restart after delivery")
        self.checkpoint = checkpoint
        return checkpoint

    def write_manifest(self, manifest) -> None:
        self.manifests.append(manifest)


class Source:
    def __init__(self, messages: tuple[Message, ...]) -> None:
        self.messages = messages

    async def fetch_after(
        self, _checkpoint: Checkpoint, *, limit: int | None = None
    ) -> tuple[Message, ...]:
        return self.messages if limit is None else self.messages[:limit]

    async def latest_message_id(self) -> int:
        return self.messages[-1].id


class Analyzer:
    async def extract(
        self, chunk: MessageChunk, _policy: AnalysisPolicy, _run_dir: Path
    ) -> ChunkResult:
        return ChunkResult(0, tuple(message.id for message in chunk.messages), "{}")

    async def synthesize(self, _chunks, _policy, expected, _run_dir, *, source_links):
        assert expected == frozenset(source_links)
        return AnalysisResult(
            (), "Acceptance analysis", processed_message_ids=tuple(sorted(expected))
        )


class Renderer:
    def render(self, _analysis, context) -> RenderedReport:
        return RenderedReport("summary", "# report\n", "report.md", context.run_id)


class Reports:
    def __init__(self, state: State, root: Path) -> None:
        self.state, self.root = state, root

    def write(self, report: RenderedReport) -> Path:
        self.state.events.append("write")
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        return path


class Publisher:
    def __init__(self, state: State) -> None:
        self.state = state

    async def publish(self, _report, _path) -> DeliveryReceipt:
        self.state.events.append("publish")
        return DeliveryReceipt(1, 2)


def _messages() -> tuple[Message, ...]:
    fixture = json.loads((Path(__file__).parent / "fixtures" / "messages_201.json").read_text())
    return tuple(
        Message(
            item["id"],
            datetime.fromisoformat(item["timestamp"]),
            item["text"],
            item["url"],
            item["media_type"],
            item["reply_to_id"],
            item["forwarded_from"],
        )
        for item in fixture["messages"]
    )


def _run(tmp_path: Path, state: State) -> RunDigestDependencies:
    messages = _messages()
    return RunDigestDependencies(
        Source(messages),
        state,
        state,
        lambda _path: nullcontext(),
        Analyzer(),
        Renderer(),
        Reports(state, tmp_path / "reports"),
        Publisher(state),
        lambda: datetime(2026, 7, 20, tzinfo=UTC),
    )


def _request(tmp_path: Path) -> RunDigestRequest:
    return RunDigestRequest(
        AnalysisPolicy("acceptance"),
        BatchWindow(50, 50_000),
        ZoneInfo("Asia/Ho_Chi_Minh"),
        tmp_path / "reports",
        tmp_path / "run.lock",
        30,
    )


@pytest.mark.asyncio
async def test_acceptance_accounts_all_messages_and_delivers_before_checkpoint(
    tmp_path: Path,
) -> None:
    state = State()
    outcome = await RunDigest().execute(_request(tmp_path), _run(tmp_path, state))
    assert outcome.status == "delivered"
    assert state.checkpoint.last_processed_message_id == 1201
    assert state.events == ["write", "publish", "commit"]
    assert [manifest.status for manifest in state.manifests][-2:] == ["delivered", "committed"]


@pytest.mark.asyncio
async def test_restart_after_delivery_replays_the_batch_until_checkpoint_commits(
    tmp_path: Path,
) -> None:
    state = State(fail_once=True)
    with pytest.raises(Exception, match="digest run failed"):
        await RunDigest().execute(_request(tmp_path), _run(tmp_path, state))
    assert state.checkpoint == Checkpoint(1000)
    assert state.manifests[-1].status == "delivered_uncommitted"
    outcome = await RunDigest().execute(_request(tmp_path), _run(tmp_path, state))
    assert outcome.status == "delivered"
    assert state.checkpoint == Checkpoint(1201)


@pytest.mark.asyncio
async def test_legacy_path_carries_zero_incident_counts_without_incident_store(
    tmp_path: Path,
) -> None:
    """Additive Task 9 defaults: no store means no incident accounting, same delivery."""
    from mbi.domain.incidents import IncidentCounts

    state = State()
    outcome = await RunDigest().execute(_request(tmp_path), _run(tmp_path, state))
    assert outcome.status == "delivered"
    assert outcome.incident_counts == IncidentCounts(input_messages=201)
    assert state.events == ["write", "publish", "commit"]
