"""Task 9 enforcement tests (TDD RED first).

Enforce projection behind ``incidents.mode == "enforce"``; shadow mode stays
byte-equivalent (covered by ``test_incident_shadow.py``).

Debt locked by this file:
- N1 (real decisions): production staging must persist ``plan.decision`` so no
  observation stays ``"unassigned"``.
- N2 (single UoW): checkpoint/incident/run/outbox land in ONE operational
  transaction; the legacy checkpoint path stays untouched when a store exists.
- N3 (composition audit factory): the audit reader comes from the composition
  root, never from an ``importlib`` lazy-load inside ``cli.py``.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from mbi.adapters.report.markdown import MarkdownReportAdapter
from mbi.adapters.state.sqlite_store import (
    SQLiteOperationalStore,
    read_observation_decision,
)
from mbi.application.incidents import IncidentResolver
from mbi.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mbi.configuration.models import DedupPolicy, IncidentPolicyConfig
from mbi.domain.incidents import IncidentCounts, ObservationFact, ObservationFeatures
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    AnalysisRule,
    BatchWindow,
    Checkpoint,
    ChunkResult,
    Finding,
    Message,
    RenderedReport,
    SourceReference,
)

_OBSERVED_AT = datetime(2026, 8, 25, tzinfo=UTC)
_ZONE = ZoneInfo("Asia/Ho_Chi_Minh")


class Source:
    def __init__(self, messages: tuple[Message, ...]) -> None:
        self.messages = messages

    async def fetch_after(
        self, checkpoint: Checkpoint, *, limit: int | None = None
    ) -> tuple[Message, ...]:
        pending = tuple(
            item for item in self.messages if item.id > checkpoint.last_processed_message_id
        )
        return pending if limit is None else pending[:limit]

    async def latest_message_id(self) -> int:
        return self.messages[-1].id if self.messages else 0


class State:
    """Legacy checkpoint/manifest path; must stay quiet when a store exists."""

    def __init__(self) -> None:
        self.checkpoint = Checkpoint(41)
        self.manifests: list = []
        self.events: list[str] = []

    def load(self) -> Checkpoint:
        return self.checkpoint

    def load_required(self) -> Checkpoint:
        return self.checkpoint

    def bootstrap(self, latest_id: int) -> Checkpoint:
        self.checkpoint = Checkpoint(latest_id)
        return self.checkpoint

    def commit(self, checkpoint: Checkpoint) -> Checkpoint:
        self.events.append("commit")
        self.checkpoint = checkpoint
        return checkpoint

    def write_manifest(self, manifest) -> None:
        self.manifests.append(manifest)


def _message(message_id: int, url: str | None = None) -> Message:
    return Message(
        message_id,
        datetime(2026, 8, 25, tzinfo=UTC),
        f"incident body {message_id}",
        url,
        None,
        None,
        None,
    )


def _background_fact(message_id: int) -> ObservationFact:
    return ObservationFact(
        type="scope_impact",
        value="Previously reported background",
        claim_status="confirmed",
        evidence=(f"message:{message_id}",),
    )


def _first_features() -> ObservationFeatures:
    return ObservationFeatures(
        message_id=42,
        identifiers=("CVE-2026-0001",),
        actors=(),
        malware=(),
        victims=(),
        vendors_products=(),
        event_time=_OBSERVED_AT,
        facts=(_background_fact(42),),
        impact=(),
        exploitation=(),
        source_role="news",
        confidence=0.92,
        matched_rule_ids=("breach",),
        priority="high",
        identity_by_rule={"breach": {"identifiers": "CVE-2026-0001"}},
    )


def _second_features(kind: str) -> ObservationFeatures:
    if kind == "material_update":
        facts = (
            _background_fact(43),
            ObservationFact(
                type="exfiltration_leak",
                value="200 GB exfiltrated",
                claim_status="confirmed",
                evidence=("message:43",),
            ),
        )
    elif kind == "uncertain":
        facts = (
            _background_fact(43),
            ObservationFact(
                type="unverified_rumor",
                value="Unverified rumor detail",
                claim_status="unconfirmed",
                evidence=("message:43",),
            ),
        )
    else:
        facts = (_background_fact(43),)
    return ObservationFeatures(
        message_id=43,
        identifiers=("CVE-2026-0001",),
        actors=(),
        malware=(),
        victims=(),
        vendors_products=(),
        event_time=_OBSERVED_AT,
        facts=facts,
        impact=(),
        exploitation=(),
        source_role="news",
        confidence=0.92,
        matched_rule_ids=("breach",),
        priority="high",
        identity_by_rule={"breach": {"identifiers": "CVE-2026-0001"}},
    )


def _second_finding(kind: str) -> Finding:
    if kind == "material_update":
        return Finding(
            "breach",
            "high",
            "Incident delta finding",
            ("Previously reported background", "200 GB exfiltrated"),
            (SourceReference(43, None),),
        )
    if kind == "uncertain":
        return Finding(
            "breach",
            "high",
            "Uncertain incident body",
            ("Uncertain incident body detail",),
            (SourceReference(43, None),),
        )
    return Finding(
        "breach",
        "high",
        "Repeated incident body",
        ("Repeated incident body detail",),
        (SourceReference(43, None),),
    )


class Analyzer:
    def __init__(self, kind: str) -> None:
        self._kind = kind

    async def extract(self, chunk, _policy, _run_dir) -> ChunkResult:
        ordered = tuple(
            _first_features() if item.id == 42 else _second_features(self._kind)
            for item in chunk.messages
        )
        return ChunkResult(0, tuple(item.id for item in chunk.messages), "{}", ordered)

    async def synthesize(
        self, _chunks, _policy, expected, _run_dir, *, source_links
    ) -> AnalysisResult:
        assert expected == frozenset(source_links)
        ordered = tuple(sorted(expected))
        finding = _second_finding(self._kind) if 43 in ordered else _first_finding()
        return AnalysisResult((finding,), "Enforcement analysis", processed_message_ids=ordered)


def _analyzer_for(kind: str) -> Analyzer:
    return Analyzer(kind)


def _first_finding() -> Finding:
    return Finding(
        "breach",
        "high",
        "Original incident body",
        ("Previously reported background",),
        (SourceReference(42, None),),
    )


class Publisher:
    def __init__(self) -> None:
        self._next_id = 500

    async def publish(self, _report, _path):  # pragma: no cover - legacy path only
        from mbi.domain.models import DeliveryReceipt

        return DeliveryReceipt(1, 2)

    async def send_summary(self, _report: RenderedReport) -> int:
        self._next_id += 1
        return self._next_id

    async def send_document(self, _report: RenderedReport, _path: Path) -> int:
        self._next_id += 1
        return self._next_id


class Reports:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.last: RenderedReport | None = None

    def write(self, report: RenderedReport) -> Path:
        self.last = report
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        return path


def _policy(mode: str) -> IncidentPolicyConfig:
    if mode == "enforce":
        return replace(IncidentPolicyConfig.defaults(), mode="enforce")
    return IncidentPolicyConfig.defaults()


def _request(tmp_path: Path, mode: str) -> RunDigestRequest:
    request = RunDigestRequest(
        AnalysisPolicy("rules"),
        BatchWindow(10, 1000),
        _ZONE,
        tmp_path / "reports",
        tmp_path / "run.lock",
        1,
    )
    return replace(request, incident_mode=mode)


def _deps(
    tmp_path: Path,
    state: State,
    store: SQLiteOperationalStore,
    messages: tuple[Message, ...],
    analyzer: Analyzer,
    reports: Reports,
    mode: str,
) -> RunDigestDependencies:
    return RunDigestDependencies(
        Source(messages),
        state,
        state,
        lambda _path: nullcontext(),
        analyzer,
        MarkdownReportAdapter(),
        reports,
        Publisher(),
        lambda: _OBSERVED_AT,
        outbox=store.outbox,
        operational_store=store,
        incident_resolver=IncidentResolver(_policy(mode), {"breach": DedupPolicy(True, "unlimited", ("identifiers",), ("scope_impact", "exfiltration_leak"), ("cisa.gov",))}, "rules"),
    )


async def _second_report(
    tmp_path: Path, kind: str, *, mode: str = "enforce"
) -> tuple[RenderedReport, object, SQLiteOperationalStore, State]:
    """Run message 42, then message 43 of one incident; return the 2nd report."""
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    state = State()
    reports = Reports(tmp_path / "reports")
    first = await RunDigest().execute(
        _request(tmp_path, mode),
        _deps(tmp_path, state, store, (_message(42),), _analyzer_for(kind), reports, mode),
    )
    assert first.status == "delivered"
    outcome = await RunDigest().execute(
        _request(tmp_path, mode),
        _deps(tmp_path, state, store, (_message(43),), _analyzer_for(kind), reports, mode),
    )
    assert outcome.status == "delivered"
    assert reports.last is not None
    return reports.last, outcome, store, state


@pytest.mark.asyncio
async def test_enforce_suppresses_same_incident_without_material_delta(tmp_path: Path) -> None:
    report, outcome, _store, _state = await _second_report(tmp_path, "duplicate_observation")
    assert "Repeated incident body" not in report.markdown
    assert report.counters.duplicate_observations == 1
    assert report.counters.input_messages == 1
    assert outcome.incident_counts.duplicate_observations == 1


@pytest.mark.asyncio
async def test_enforce_renders_only_material_delta(tmp_path: Path) -> None:
    report, outcome, _store, _state = await _second_report(tmp_path, "material_update")
    assert "200 GB exfiltrated" in report.markdown
    assert "Previously reported background" not in report.markdown
    assert report.counters.material_updates == 1
    assert outcome.incident_counts.material_updates == 1


@pytest.mark.asyncio
async def test_uncertain_always_remains_visible(tmp_path: Path) -> None:
    report, outcome, _store, _state = await _second_report(tmp_path, "uncertain")
    assert "Uncertain incident body" in report.markdown
    assert "uncertain" in report.markdown.casefold()
    assert report.counters.uncertain_observations == 1
    assert outcome.incident_counts.uncertain_observations == 1


@pytest.mark.asyncio
async def test_production_path_persists_real_decision_kinds(tmp_path: Path) -> None:
    """N1: staging records plan.decision; no observation stays 'unassigned'."""
    _report, _outcome, store, _state = await _second_report(tmp_path, "duplicate_observation")
    database = tmp_path / "mti-state.sqlite"
    assert read_observation_decision(database, 42) == "new_incident"
    assert read_observation_decision(database, 43) == "duplicate_observation"
    with sqlite3.connect(database) as connection:
        snapshot = json.loads(connection.execute(
            "SELECT payload_json FROM rule_policy_snapshots WHERE policy_hash = 'rules'"
        ).fetchone()[0])
    assert snapshot["rules_hash"] == "rules"
    assert "rules" in snapshot
    assert "priorities" in snapshot
    with sqlite3.connect(database) as connection:
        audit = json.loads(connection.execute(
            "SELECT audit_json FROM observations WHERE message_id = 43"
        ).fetchone()[0])
    assert audit["canonical_summary"] == "Repeated incident body"


@pytest.mark.asyncio
async def test_incident_only_batch_skips_synthesis_rendering_and_delivery(tmp_path: Path) -> None:
    """MTI batch mode persists observations without creating a report artifact."""
    class ExtractOnlyAnalyzer(Analyzer):
        async def synthesize(self, *_args, **_kwargs):
            raise AssertionError("incident-only batches must not synthesize")

    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    state = State()
    reports = Reports(tmp_path / "reports")
    outcome = await RunDigest().execute(
        replace(_request(tmp_path, "enforce"), emit_batch_report=False),
        _deps(
            tmp_path, state, store, (_message(42),),
            ExtractOnlyAnalyzer("duplicate_observation"), reports, "enforce",
        ),
    )

    assert outcome.status == "committed"
    assert outcome.report_path is None
    assert reports.last is None
    assert store.checkpoints.load_required() == Checkpoint(42)
    assert read_observation_decision(tmp_path / "mti-state.sqlite", 42) == "new_incident"
    assert store.outbox.pending(limit=50) == ()


@pytest.mark.asyncio
async def test_batch_policy_reload_changes_extraction_synthesis_and_dedup_snapshot(tmp_path: Path) -> None:
    dedup = {
        "enabled": True,
        "ttl_hours": "unlimited",
        "identity_fields": ("identifiers",),
        "material_fact_types": ("scope_impact",),
        "authoritative_sources": (),
    }
    policy_a = AnalysisPolicy("policy-a", rules=(AnalysisRule("breach", "high", "A", {}, dedup),))
    policy_b = AnalysisPolicy(
        "policy-b",
        rules=(AnalysisRule("breach", "high", "B", {}, {**dedup, "enabled": False}),),
    )
    seen_extract: list[str] = []
    seen_synthesis: list[str] = []

    class ReloadingAnalyzer(Analyzer):
        async def extract(self, chunk, policy, run_dir):
            seen_extract.append(policy.rules_hash)
            return await super().extract(chunk, policy, run_dir)

        async def synthesize(self, chunks, policy, expected, run_dir, *, source_links):
            seen_synthesis.append(policy.rules_hash)
            return await super().synthesize(chunks, policy, expected, run_dir, source_links=source_links)

    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    state = State()
    reports = Reports(tmp_path / "reports")
    request = replace(
        _request(tmp_path, "enforce"),
        policy=policy_a,
        batch=BatchWindow(1, 1000),
        policy_loader=lambda index: (policy_a, policy_b)[index],
    )
    outcome = await RunDigest().execute(
        request,
            _deps(tmp_path, state, store, (_message(42), _message(43)), ReloadingAnalyzer("duplicate_observation"), reports, "enforce"),
    )
    assert outcome.status == "delivered"
    assert seen_extract == ["policy-a", "policy-b"]
    assert seen_synthesis == ["policy-a", "policy-b"]
    assert read_observation_decision(tmp_path / "mti-state.sqlite", 43) == "uncertain"
    with sqlite3.connect(tmp_path / "mti-state.sqlite") as connection:
        hashes = [row[0] for row in connection.execute(
            "SELECT policy_hash FROM rule_policy_snapshots ORDER BY policy_hash"
        )]
    assert hashes == ["policy-a", "policy-b"]


@pytest.mark.asyncio
async def test_same_batch_merges_matching_incident_and_keeps_source_urls(tmp_path: Path) -> None:
    """A later observation can match the incident planned earlier in its batch."""
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    state = State()
    reports = Reports(tmp_path / "reports")
    messages = (
        _message(42, "https://t.me/c/1640733377/42"),
        _message(43, "https://t.me/c/1640733377/43"),
    )

    outcome = await RunDigest().execute(
        _request(tmp_path, "enforce"),
        _deps(
            tmp_path,
            state,
            store,
            messages,
            _analyzer_for("duplicate_observation"),
            reports,
            "enforce",
        ),
    )

    assert outcome.incident_counts.new_incidents == 1
    assert outcome.incident_counts.duplicate_observations == 1
    assert read_observation_decision(tmp_path / "mti-state.sqlite", 43) == "duplicate_observation"
    with sqlite3.connect(tmp_path / "mti-state.sqlite") as connection:
        source_rows = connection.execute(
            "SELECT message_id, canonical_url FROM incident_sources ORDER BY message_id"
        ).fetchall()
    assert source_rows == [
        (42, "https://t.me/c/1640733377/42"),
        (43, "https://t.me/c/1640733377/43"),
    ]


@pytest.mark.asyncio
async def test_run_state_commits_in_one_operational_transaction(tmp_path: Path) -> None:
    """N2: unified UoW advances checkpoint+incidents+outbox; legacy commit unused."""
    _report, outcome, store, state = await _second_report(tmp_path, "duplicate_observation")
    assert "commit" not in state.events
    assert store.checkpoints.load_required() == Checkpoint(43)
    assert store.runs.get(outcome.run_id) is not None
    assert store.outbox.pending(limit=50) == ()
    assert read_observation_decision(tmp_path / "mti-state.sqlite", 43) is not None


@pytest.mark.asyncio
async def test_dry_run_stages_no_operational_state(tmp_path: Path) -> None:
    """N2: dry-run resolves in memory but persists neither incidents nor checkpoint."""
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    state = State()
    reports = Reports(tmp_path / "reports")
    request = replace(_request(tmp_path, "enforce"), dry_run=True)
    outcome = await RunDigest().execute(
        request,
        _deps(
            tmp_path,
            state,
            store,
            (_message(42),),
            _analyzer_for("duplicate_observation"),
            reports,
            "enforce",
        ),
    )
    assert outcome.status == "dry_run"
    assert store.checkpoints.load() is None
    assert read_observation_decision(tmp_path / "mti-state.sqlite", 42) is None


def test_audit_reader_factory_lives_in_composition_root(tmp_path: Path) -> None:
    """N3: composition owns the audit reader; cli.py never lazy-loads adapters."""
    import mbi.cli as cli_module
    from mbi.composition.builtins import open_audit_reader

    assert "importlib" not in Path(cli_module.__file__).read_text(encoding="utf-8")
    database = tmp_path / "mti-state.sqlite"
    store = SQLiteOperationalStore(database)
    store.initialize()
    reader = open_audit_reader(database)
    assert reader.explain_observation(999) is None
    assert reader.outbox_counts().pending == 0


def test_enforce_context_defaults_keep_shadow_byte_equivalent() -> None:
    """Additive defaults: an empty incident context renders exactly like legacy."""
    from tests.test_report import sample_context, sample_result

    legacy = MarkdownReportAdapter().render(sample_result(), sample_context())
    assert isinstance(legacy.counters, IncidentCounts)
    assert legacy.counters == IncidentCounts()
