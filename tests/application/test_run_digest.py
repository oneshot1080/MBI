from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mbi.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
    _has_security_signals,
    _remember_planned_incident,
)
from mbi.domain.incidents import (
    Incident,
    ObservationFact,
    ObservationFeatures,
    RuleIncidentDecision,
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
        self.last_limit: object = "unset"

    async def fetch_after(
        self, _checkpoint: Checkpoint, *, limit: int | None = None
    ) -> tuple[Message, ...]:
        self.last_limit = limit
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
async def test_request_fetch_limit_is_forwarded_to_source(tmp_path: Path) -> None:
    messages = (Message(11, datetime(2026, 7, 20, tzinfo=UTC), "x", None, None, None, None),)
    source = Source(messages)
    dependencies = replace(_deps(tmp_path, State(), messages), source=source)

    await RunDigest().execute(replace(_request(tmp_path), fetch_limit=25), dependencies)

    assert source.last_limit == 25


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
async def test_analysis_concurrency_is_bounded_by_parallel_chunks(tmp_path: Path) -> None:
    class ConcurrencyAnalyzer(Analyzer):
        def __init__(self) -> None:
            self.active = 0
            self.peak = 0

        async def extract(self, chunk, policy, run_dir):
            self.active += 1
            self.peak = max(self.peak, self.active)
            try:
                await asyncio.sleep(0.01)
                return await super().extract(chunk, policy, run_dir)
            finally:
                self.active -= 1

    analyzer = ConcurrencyAnalyzer()
    messages = tuple(
        Message(message_id, datetime(2026, 7, 20, tzinfo=UTC), "x", None, None, None, None)
        for message_id in (11, 12, 13, 14)
    )
    request = replace(
        _request(tmp_path),
        batch=BatchWindow(1, 1000),
        analysis_max_parallel_chunks=2,
    )
    dependencies = replace(_deps(tmp_path, State(), messages), analyzer=analyzer)

    outcome = await RunDigest().execute(request, dependencies)

    assert outcome.status == "delivered"
    assert analyzer.peak == 2


@pytest.mark.asyncio
async def test_run_manifest_records_analyzer_telemetry_delta(tmp_path: Path) -> None:
    class TelemetryAnalyzer(Analyzer):
        def __init__(self) -> None:
            self.counts = {
                "codex_invocations": 7,
                "analysis_attempts": 9,
                "prompt_bytes": 1000,
                "input_bytes": 2000,
                "rules_bytes": 3000,
                "schema_bytes": 4000,
                "bytes_out": 500,
                "gatekeeper_evaluated": 11,
                "gatekeeper_filtered": 5,
                "gatekeeper_hard_passed": 3,
            }

        def telemetry(self) -> dict[str, int]:
            return dict(self.counts)

        async def extract(self, chunk, policy, run_dir):
            self.counts["codex_invocations"] += 1
            self.counts["analysis_attempts"] += 1
            self.counts["prompt_bytes"] += 100
            self.counts["input_bytes"] += 200
            self.counts["rules_bytes"] += 300
            self.counts["schema_bytes"] += 400
            self.counts["bytes_out"] += 50
            self.counts["gatekeeper_evaluated"] += 2
            self.counts["gatekeeper_filtered"] += 1
            self.counts["gatekeeper_hard_passed"] += 1
            return await super().extract(chunk, policy, run_dir)

    analyzer = TelemetryAnalyzer()
    state = State()
    messages = (
        Message(11, datetime(2026, 7, 20, tzinfo=UTC), "x", None, None, None, None),
        Message(12, datetime(2026, 7, 20, tzinfo=UTC), "y", None, None, None, None),
    )
    request = replace(_request(tmp_path), batch=BatchWindow(1, 1000))
    dependencies = replace(_deps(tmp_path, state, messages), analyzer=analyzer)

    await RunDigest().execute(request, dependencies)

    telemetry = state.manifests[-1].telemetry
    assert telemetry.codex_invocations == 2
    assert telemetry.analysis_attempts == 2
    assert telemetry.prompt_bytes == 200
    assert telemetry.input_bytes == 400
    assert telemetry.rules_bytes == 600
    assert telemetry.schema_bytes == 800
    assert telemetry.bytes_out == 100
    assert telemetry.gatekeeper_evaluated == 4
    assert telemetry.gatekeeper_filtered == 2
    assert telemetry.gatekeeper_hard_passed == 2
    assert telemetry.duration_ms >= 0


@pytest.mark.asyncio
async def test_run_manifest_telemetry_is_zero_without_analyzer_support(tmp_path: Path) -> None:
    state = State()
    messages = (Message(11, datetime(2026, 7, 20, tzinfo=UTC), "x", None, None, None, None),)

    await RunDigest().execute(_request(tmp_path), _deps(tmp_path, state, messages))

    telemetry = state.manifests[-1].telemetry
    assert telemetry.codex_invocations == 0
    assert telemetry.analysis_attempts == 0
    assert telemetry.bytes_out == 0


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


def _obs_features(**kwargs) -> ObservationFeatures:
    defaults = dict(
        message_id=72000,
        identifiers=(),
        actors=(),
        malware=(),
        victims=(),
        vendors_products=(),
        event_time=None,
        facts=(),
        impact=(),
        exploitation=(),
        source_role="third_party_report",
        confidence=0.9,
        matched_rule_ids=(),
    )
    defaults.update(kwargs)
    return ObservationFeatures(**defaults)


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(
            message_id=72623,
            vendors_products=("Microsoft; Windows 11",),
            facts=(ObservationFact("telemetry_behavior", "Windows 11 telemetry collects AI tool usage", "unverified", ()),),
            impact=("Privacy risk",),
        ),
        dict(
            message_id=72555,
            victims=("Meta", "Facebook"),
            vendors_products=("Meta; Facebook",),
            facts=(ObservationFact("regulatory_fine", "Italy fines Meta 805M EUR", "confirmed", ()),),
            impact=("GDPR compliance risk",),
        ),
        dict(
            message_id=72552,
            vendors_products=("Apple; macOS 27.3 Beta 2",),
            facts=(ObservationFact("security_feature_change", "macOS beta adds folder Full Disk Access", "confirmed", ()),),
        ),
        dict(
            message_id=72548,
            vendors_products=("Microsoft; Microsoft 365",),
            facts=(ObservationFact("incident_cause", "Internal lock contention outage, not an external attack", "unverified", ()),),
            impact=("Global M365 outage",),
        ),
        dict(
            message_id=72512,
            malware=("XMRig", "Gh0st RAT"),
            facts=(ObservationFact("roundup_report", "Weekly roundup covering Chrome, Windows, and older botnets", "unverified", ()),),
        ),
        dict(
            message_id=72568,
            victims=("District hospital",),
            facts=(ObservationFact("incident", "IT disruption", "unverified", ()),),
            impact=("Hospital IT outage",),
        ),
    ],
)
def test_has_security_signals_excludes_non_security_noise_and_roundups(kwargs: dict) -> None:
    assert _has_security_signals(_obs_features(**kwargs)) is False


def test_has_security_signals_keeps_genuine_unmatched_security_threats() -> None:
    assert _has_security_signals(_obs_features(identifiers=("CVE-2026-114938",))) is True
    assert _has_security_signals(_obs_features(malware=("KUKURAT",))) is True
    assert _has_security_signals(_obs_features(actors=("Lazarus Group",))) is True
    assert _has_security_signals(
        _obs_features(
            vendors_products=("Bitcoin Core; Bitcoin Core",),
            victims=("Bitcoin Core nodes",),
            exploitation=("Unauthenticated TCP socket crash",),
        )
    ) is True
    assert _has_security_signals(_obs_features(matched_rule_ids=("rce-lpe-vulnerability",))) is True


class _EmptyCandidates:
    def candidates(self, _features, _observed_at, *_args, **_kwargs):
        return ()


class _FakeOperationalStore:
    def __init__(self) -> None:
        self.incidents = _EmptyCandidates()


class _PassthroughResolver:
    def for_snapshot(self, _snapshot):
        return self

    def populate_rule_identities(self, features, *, observed_at):
        return features


@pytest.mark.parametrize(
    ("filtered_by", "expected_reason"),
    [(None, "non_security_noise"), ("stage1_gatekeeper", "gatekeeper_filtered")],
)
def test_gatekeeper_filtered_observation_keeps_its_own_reason_code(
    tmp_path: Path, filtered_by: str | None, expected_reason: str
) -> None:
    message = Message(72000, datetime(2026, 7, 20, tzinfo=UTC), "chat", None, None, None, None)
    dependencies = replace(
        _deps(tmp_path, State(), (message,)),
        operational_store=_FakeOperationalStore(),
        incident_resolver=_PassthroughResolver(),
    )

    plans, _ = RunDigest()._resolve_incident_plans(
        (_obs_features(filtered_by=filtered_by),),
        (message,),
        datetime(2026, 7, 20, tzinfo=UTC),
        dependencies,
        {},
    )

    assert plans[0].decision.kind == "excluded"
    assert plans[0].decision.reason_codes == (expected_reason,)


def test_planned_incident_index_never_keys_on_a_missing_incident_id() -> None:
    observed_at = datetime(2026, 7, 20, tzinfo=UTC)
    incident = Incident("inc-1", observed_at, observed_at, ("CVE-2026-1",), ())
    unresolved = RuleIncidentDecision(
        "breach", None, "uncertain", ("no_rule_match",), observed_at, "policy"
    )
    resolved = RuleIncidentDecision(
        "breach", "inc-9", "new_incident", ("created",), observed_at, "policy"
    )

    planned: dict[str, dict[str, Incident]] = {}
    _remember_planned_incident(planned, unresolved, incident)
    _remember_planned_incident(planned, resolved, incident)

    assert sorted(planned["breach"]) == ["inc-1", "inc-9"]
    assert None not in planned["breach"]
