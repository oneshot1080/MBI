from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime
import json
from dataclasses import replace
from pathlib import Path

import pytest

from mbi.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    BatchWindow,
    Checkpoint,
    DeliveryReceipt,
    Message,
    RenderedReport,
)


class Source:
    def __init__(self, messages: tuple[Message, ...]) -> None:
        self.messages = messages

    async def fetch_after(self, _checkpoint: Checkpoint) -> tuple[Message, ...]:
        return self.messages

    async def latest_message_id(self) -> int:
        return self.messages[-1].id if self.messages else 0


class State:
    def __init__(self, fail_commit: bool = False) -> None:
        self.checkpoint = Checkpoint(10)
        self.manifests = []
        self.events: list[str] = []
        self.fail_commit = fail_commit

    def load(self) -> Checkpoint:
        return self.checkpoint

    def load_required(self) -> Checkpoint:
        return self.checkpoint

    def bootstrap(self, latest_id: int) -> Checkpoint:
        self.checkpoint = Checkpoint(latest_id)
        return self.checkpoint

    def commit(self, checkpoint: Checkpoint) -> Checkpoint:
        self.events.append("commit")
        if self.fail_commit:
            raise RuntimeError("commit failed")
        self.checkpoint = checkpoint
        return checkpoint

    def write_manifest(self, manifest) -> None:
        self.manifests.append(manifest)


class Analyzer:
    async def extract(self, chunk, _policy, _run_dir):
        return type(
            "Chunk",
            (),
            {
                "chunk_index": 0,
                "message_ids": tuple(item.id for item in chunk.messages),
                "content": "{}",
            },
        )()

    async def synthesize(self, _chunks, _policy, expected, _run_dir, *, source_links):
        assert expected == frozenset(source_links)
        return AnalysisResult((), "no findings", processed_message_ids=tuple(sorted(expected)))


class Renderer:
    def render(self, _analysis, context) -> RenderedReport:
        return RenderedReport("summary", "# report", "report.md", context.run_id)


class Reports:
    def __init__(self, events: list[str], root: Path) -> None:
        self.events, self.root = events, root

    def write(self, report: RenderedReport) -> Path:
        self.events.append("write")
        self.root.mkdir(exist_ok=True)
        path = self.root / report.filename
        path.write_text(report.markdown)
        return path


class Publisher:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def publish(self, _report, _path) -> DeliveryReceipt:
        self.events.append("publish")
        return DeliveryReceipt(1, 2)


def _request(tmp_path: Path) -> RunDigestRequest:
    return RunDigestRequest(
        AnalysisPolicy("rules"),
        BatchWindow(10, 1000),
        datetime.now().astimezone().tzinfo,
        tmp_path / "reports",
        tmp_path / "run.lock",
        1,
    )


def _deps(tmp_path: Path, state: State, messages: tuple[Message, ...]) -> RunDigestDependencies:
    return RunDigestDependencies(
        Source(messages),
        state,
        state,
        lambda _path: nullcontext(),
        Analyzer(),
        Renderer(),
        Reports(state.events, tmp_path),
        Publisher(state.events),
        lambda: datetime(2026, 7, 20, tzinfo=UTC),
    )


@pytest.mark.asyncio
async def test_delivery_is_manifested_before_checkpoint_commit(tmp_path: Path) -> None:
    state = State()
    outcome = await RunDigest().execute(
        _request(tmp_path),
        _deps(
            tmp_path,
            state,
            (Message(11, datetime(2026, 7, 20, tzinfo=UTC), "x", None, None, None, None),),
        ),
    )

    assert outcome.status == "delivered"
    assert state.events == ["write", "publish", "commit"]
    assert [item.status for item in state.manifests][-2:] == ["delivered", "committed"]


@pytest.mark.asyncio
async def test_each_batch_keeps_full_policy_snapshot_for_replay(tmp_path: Path) -> None:
    request = _request(tmp_path)
    outcome = await RunDigest().execute(
        request,
        _deps(
            tmp_path,
            State(),
            (
                Message(11, datetime(2026, 7, 20, tzinfo=UTC), "x", None, None, None, None),
                Message(12, datetime(2026, 7, 20, tzinfo=UTC), "y", None, None, None, None),
            ),
        ),
    )
    snapshots = sorted((tmp_path / "reports" / ".runs" / outcome.run_id).glob("extract-*/policy-snapshot.json"))
    assert len(snapshots) == 1
    payload = json.loads(snapshots[0].read_text(encoding="utf-8"))
    assert payload["rules_hash"] == request.policy.rules_hash
    assert "rules" in payload
    assert "priorities" in payload


@pytest.mark.asyncio
async def test_policy_loader_reloads_snapshot_for_each_batch(tmp_path: Path) -> None:
    policies = (AnalysisPolicy("policy-a"), AnalysisPolicy("policy-b"))
    seen: list[str] = []

    class ReloadingAnalyzer(Analyzer):
        async def extract(self, chunk, policy, run_dir):
            seen.append(policy.rules_hash)
            return await super().extract(chunk, policy, run_dir)

    request = replace(
        _request(tmp_path),
        batch=BatchWindow(1, 1000),
        policy_loader=lambda batch_index: policies[batch_index],
    )
    state = State()
    dependencies = _deps(
        tmp_path,
        state,
        (
            Message(11, datetime(2026, 7, 20, tzinfo=UTC), "x", None, None, None, None),
            Message(12, datetime(2026, 7, 20, tzinfo=UTC), "y", None, None, None, None),
        ),
    )
    dependencies = replace(dependencies, analyzer=ReloadingAnalyzer())
    outcome = await RunDigest().execute(request, dependencies)
    assert outcome.status == "delivered"
    assert seen == ["policy-a", "policy-b"]
    snapshots = sorted((tmp_path / "reports" / ".runs" / outcome.run_id).glob("extract-*/policy-snapshot.json"))
    assert [json.loads(path.read_text(encoding="utf-8"))["rules_hash"] for path in snapshots] == [
        "policy-a", "policy-b"
    ]


@pytest.mark.asyncio
async def test_commit_failure_is_reported_as_delivered_uncommitted(tmp_path: Path) -> None:
    state = State(fail_commit=True)
    with pytest.raises(Exception, match="digest run failed"):
        await RunDigest().execute(
            _request(tmp_path),
            _deps(
                tmp_path,
                state,
                (Message(11, datetime(2026, 7, 20, tzinfo=UTC), "x", None, None, None, None),),
            ),
        )

    assert state.checkpoint.last_processed_message_id == 10
    assert state.manifests[-1].status == "delivered_uncommitted"
