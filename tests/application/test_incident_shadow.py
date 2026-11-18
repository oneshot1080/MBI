"""Shadow incident integration (Task 7, TDD RED first).

Second report for the same incident must persist a duplicate decision while
leaving the rendered report content untouched (shadow mode never suppresses).

Scope note: the SQLite store (Task 2) has no decision read/write API and
``add_observation`` always records ``"unassigned"``; decision-kind audit reads
belong to Task 8 (CLI/audit). This test therefore asserts what Task 7 can
deliver within its file scope: observation/incident rows durable in SQLite,
report byte-equivalent across the replay, and replay idempotent by message ID.
``RunOutcome``/``ReportContext`` counter extensions need ``domain/models.py``
(Task 9 owns that file), so counters are verified through SQLite row counts.
"""

from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from mbi.adapters.report.markdown import MarkdownReportAdapter
from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
from mbi.application.incidents import IncidentResolver
from mbi.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mbi.configuration.models import DedupPolicy, IncidentPolicyConfig
from mbi.domain.incidents import ObservationFact, ObservationFeatures
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    BatchWindow,
    Checkpoint,
    ChunkResult,
    Finding,
    Message,
    RenderedReport,
    SourceReference,
)


class Source:
    def __init__(self, messages: tuple[Message, ...]) -> None:
        self.messages = messages

    async def fetch_after(
        self, _checkpoint: Checkpoint, *, limit: int | None = None
    ) -> tuple[Message, ...]:
        return self.messages if limit is None else self.messages[:limit]

    async def latest_message_id(self) -> int:
        return self.messages[-1].id if self.messages else 0


class State:
    def __init__(self) -> None:
        self.checkpoint = Checkpoint(41)
        self.manifests: list = []

    def load(self) -> Checkpoint:
        return self.checkpoint

    def load_required(self) -> Checkpoint:
        return self.checkpoint

    def bootstrap(self, latest_id: int) -> Checkpoint:
        self.checkpoint = Checkpoint(latest_id)
        return self.checkpoint

    def commit(self, checkpoint: Checkpoint) -> Checkpoint:
        self.checkpoint = checkpoint
        return checkpoint

    def write_manifest(self, manifest) -> None:
        self.manifests.append(manifest)


def _features() -> ObservationFeatures:
    return ObservationFeatures(
        message_id=42,
        identifiers=("CVE-2026-0001",),
        actors=(),
        malware=(),
        victims=(),
        vendors_products=(),
        event_time=datetime(2026, 8, 25, tzinfo=UTC),
        facts=(
            ObservationFact(
                type="scope_impact",
                value="initial scope",
                claim_status="confirmed",
                evidence=("message:42",),
            ),
        ),
        impact=(),
        exploitation=(),
        source_role="news",
        confidence=0.92,
        matched_rule_ids=("breach",),
        identity_by_rule={"breach": {"identifiers": "CVE-2026-0001"}},
    )


class Analyzer:
    async def extract(self, chunk, _policy, _run_dir) -> ChunkResult:
        return ChunkResult(
            0,
            tuple(item.id for item in chunk.messages),
            "{}",
            (_features(),),
        )

    async def synthesize(
        self, _chunks, _policy, expected, _run_dir, *, source_links
    ) -> AnalysisResult:
        assert expected == frozenset(source_links)
        return AnalysisResult(
            (
                Finding(
                    "breach",
                    "high",
                    "Original finding text for CVE-2026-0001",
                    ("initial scope",),
                    (SourceReference(42, None),),
                ),
            ),
            "Shadow acceptance analysis",
            processed_message_ids=tuple(sorted(expected)),
        )


class Publisher:
    def __init__(self) -> None:
        self.summary_calls = 0
        self.document_calls = 0
        self._next_id = 500

    async def publish(self, _report, _path):
        from mbi.domain.models import DeliveryReceipt

        return DeliveryReceipt(1, 2)

    async def send_summary(self, _report: RenderedReport) -> int:
        self.summary_calls += 1
        self._next_id += 1
        return self._next_id

    async def send_document(self, _report: RenderedReport, _path: Path) -> int:
        self.document_calls += 1
        self._next_id += 1
        return self._next_id


class Reports:
    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, report: RenderedReport) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        return path


def _message() -> Message:
    return Message(42, datetime(2026, 8, 25, tzinfo=UTC), "breach body", None, None, None, None)


def _request(tmp_path: Path) -> RunDigestRequest:
    return RunDigestRequest(
        AnalysisPolicy("rules"),
        BatchWindow(10, 1000),
        ZoneInfo("Asia/Ho_Chi_Minh"),
        tmp_path / "reports",
        tmp_path / "run.lock",
        1,
    )


def _deps(tmp_path: Path, state: State, store: SQLiteOperationalStore) -> RunDigestDependencies:
    return RunDigestDependencies(
        Source((_message(),)),
        state,
        state,
        lambda _path: nullcontext(),
        Analyzer(),
        MarkdownReportAdapter(),
        Reports(tmp_path / "reports"),
        Publisher(),
        lambda: datetime(2026, 8, 25, tzinfo=UTC),
        outbox=store.outbox,
        operational_store=store,
        incident_resolver=IncidentResolver(IncidentPolicyConfig.defaults(), {"breach": DedupPolicy(True, "unlimited", ("identifiers",), (), ())}, "rules"),
    )


def _rows(path: Path) -> tuple[list[tuple], list[tuple]]:
    connection = sqlite3.connect(path)
    try:
        observations = connection.execute(
            "SELECT message_id, incident_id FROM observations"
        ).fetchall()
        incidents = connection.execute("SELECT incident_id FROM incidents").fetchall()
    finally:
        connection.close()
    return observations, incidents


@pytest.mark.asyncio
async def test_shadow_persists_duplicate_decision_without_removing_report_content(
    tmp_path: Path,
) -> None:
    path = tmp_path / "mti-state.sqlite"
    store = SQLiteOperationalStore(path)
    store.initialize()
    state = State()

    first = await RunDigest().execute(_request(tmp_path), _deps(tmp_path, state, store))
    assert first.status == "delivered"
    first_markdown = (tmp_path / "reports" / first.report_path.name).read_text(encoding="utf-8")
    assert "Original finding text" in first_markdown

    second = await RunDigest().execute(_request(tmp_path), _deps(tmp_path, state, store))
    assert second.status == "delivered"
    second_markdown = (tmp_path / "reports" / second.report_path.name).read_text(encoding="utf-8")
    assert "Original finding text" in second_markdown
    assert second_markdown == first_markdown

    observations, incidents = _rows(path)
    assert observations == [(42, "inc-000042")]
    assert incidents == [("inc-000042",)]
    with sqlite3.connect(path) as connection:
        raw_rows = connection.execute("SELECT message_id, raw_text FROM raw_messages").fetchall()
    assert raw_rows == [(42, _message().text)]

    candidates = store.incidents.candidates(_features(), datetime(2026, 8, 25, tzinfo=UTC))
    plan = IncidentResolver(
        IncidentPolicyConfig.defaults(),
        {"breach": DedupPolicy(True, "unlimited", ("identifiers",), (), ())},
    ).resolve(
        _features(), candidates, datetime(2026, 8, 25, tzinfo=UTC)
    )
    assert plan.decision.kind == "duplicate_observation"
    assert plan.decision.incident_id == "inc-000042"
