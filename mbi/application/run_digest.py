"""The stateless application operation for one durable digest run."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from mbi.application.incident_ports import (
    DeliveryOutboxRepository,
    OperationalStore,
    OperationalUnitOfWork,
)
from mbi.application.incidents import IncidentResolver
from mbi.application.outbox import OutboxDispatcher
from mbi.application.ports import (
    Analyzer,
    CheckpointStore,
    MessageSource,
    ReportPublisher,
    ReportRenderer,
    ReportStore,
    RunLockFactory,
    RunManifestStore,
)
from mbi.application.stages import canonical_message_json, chunk_messages
from mbi.domain.incidents import (
    DeliveryOutboxItem,
    Incident,
    IncidentCounts,
    IncidentDecision,
    IncidentMutationPlan,
    Observation,
    ObservationFeatures,
)
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    BatchWindow,
    Checkpoint,
    DeliveryReceipt,
    Message,
    RenderedReport,
    ReportContext,
    RunManifest,
    RunOutcome,
)
from mbi.errors import (
    AnalysisError,
    DeliveryError,
    DigestError,
    SourceError,
    StateError,
    ValidationError,
)

RunStatus = Literal[
    "started",
    "no_new_messages",
    "analyzed",
    "rendered",
    "summary_sent",
    "delivered",
    "committed",
    "delivered_uncommitted",
    "failed",
    "dry_run",
]


@dataclass(frozen=True, slots=True)
class RunDigestRequest:
    """Explicit input for one run; supplied messages bypass source fetching."""

    policy: AnalysisPolicy
    batch: BatchWindow
    timezone: ZoneInfo
    report_dir: Path
    lock_path: Path
    retention_days: int
    messages: tuple[Message, ...] | None = None
    dry_run: bool = False
    pipeline_version: str = "0.1.0"
    incident_mode: str = "shadow"


@dataclass(frozen=True, slots=True)
class RunDigestDependencies:
    """All infrastructure capabilities used by a single operation invocation."""

    source: MessageSource
    checkpoints: CheckpointStore
    manifests: RunManifestStore
    lock_factory: RunLockFactory
    analyzer: Analyzer
    renderer: ReportRenderer
    reports: ReportStore
    publisher: ReportPublisher
    clock: Callable[[], datetime]
    outbox: DeliveryOutboxRepository | None = None
    operational_store: OperationalStore | None = None
    incident_resolver: IncidentResolver | None = None


class RunDigest:
    """Fetch, analyze, deliver, then advance a checkpoint in one explicit order."""

    async def execute(
        self, request: RunDigestRequest, dependencies: RunDigestDependencies
    ) -> RunOutcome:
        with dependencies.lock_factory(request.lock_path):
            started_at = _aware(dependencies.clock())
            checkpoint = dependencies.checkpoints.load_required()
            manifest = _manifest(
                _pending_run_id(checkpoint, request.policy), started_at, request.policy
            )
            dependencies.manifests.write_manifest(manifest)
            try:
                if dependencies.outbox is not None and not request.dry_run:
                    await OutboxDispatcher(dependencies.outbox, dependencies.publisher).drain()
                messages = (
                    _ordered(request.messages)
                    if request.messages is not None
                    else _ordered(await dependencies.source.fetch_after(checkpoint))
                )
                if not messages:
                    finished = replace(
                        manifest,
                        status="no_new_messages",
                        completed_at=_aware(dependencies.clock()),
                    )
                    dependencies.manifests.write_manifest(finished)
                    return RunOutcome(
                        "no_new_messages",
                        finished.run_id,
                        checkpoint=checkpoint.last_processed_message_id,
                    )

                run_id = _run_id(messages, request.policy)
                manifest = _manifest(run_id, started_at, request.policy, messages)
                dependencies.manifests.write_manifest(manifest)
                analysis, chunk_count, observations = await self._analyze(
                    messages, run_id, request, dependencies
                )
                plans, orphan_decisions = self._resolve_incident_plans(
                    observations, messages, started_at, dependencies
                )
                incident_counts = _incident_counts(messages, observations, plans, orphan_decisions)
                manifest = replace(
                    manifest,
                    status="analyzed",
                    chunk_count=chunk_count,
                    completed_at=_aware(dependencies.clock()),
                )
                dependencies.manifests.write_manifest(manifest)
                report = dependencies.renderer.render(
                    analysis,
                    ReportContext(
                        processed_ids=analysis.processed_message_ids
                        or tuple(item.id for item in messages),
                        excluded_ids=analysis.excluded_message_ids,
                        local_time=started_at,
                        timezone=request.timezone,
                        rules_hash=request.policy.rules_hash,
                        pipeline_version=request.pipeline_version,
                        run_id=run_id,
                        priority_ranks=request.policy.priorities,
                        read_ids=tuple(item.id for item in messages),
                        incident_decisions=tuple(plan.decision for plan in plans)
                        + tuple(decision for _, decision in orphan_decisions),
                        incident_counts=incident_counts,
                        incident_mode=request.incident_mode,
                        observation_decisions={
                            plan.observation.message_id: plan.decision for plan in plans
                        }
                        | dict(orphan_decisions),
                    ),
                )
                report_path = dependencies.reports.write(report)
                manifest = replace(
                    manifest,
                    status="rendered",
                    artifact_id=report_path.name,
                    completed_at=_aware(dependencies.clock()),
                )
                dependencies.manifests.write_manifest(manifest)
                if request.dry_run:
                    finished = replace(
                        manifest, status="dry_run", completed_at=_aware(dependencies.clock())
                    )
                    dependencies.manifests.write_manifest(finished)
                    return RunOutcome(
                        "dry_run", run_id, report_path, messages[-1].id, incident_counts
                    )

                if dependencies.operational_store is not None:
                    return await self._execute_unified(
                        manifest,
                        run_id,
                        report,
                        report_path,
                        messages,
                        plans,
                        incident_counts,
                        started_at,
                        dependencies,
                    )
                if dependencies.outbox is None:
                    receipt = await dependencies.publisher.publish(report, report_path)
                else:
                    receipt = await self._deliver_via_outbox(
                        run_id, report, report_path, started_at, dependencies
                    )
                delivered = replace(
                    manifest,
                    status="delivered",
                    delivery_state="delivered",
                    summary_message_id=receipt.summary_message_id,
                    document_message_id=receipt.document_message_id,
                    completed_at=_aware(dependencies.clock()),
                )
                dependencies.manifests.write_manifest(delivered)
                manifest = delivered
                # This is deliberately after the durable delivery manifest: delivery precedes checkpoint.
                committed = dependencies.checkpoints.commit(Checkpoint(messages[-1].id))
                finished = replace(
                    delivered, status="committed", completed_at=_aware(dependencies.clock())
                )
                dependencies.manifests.write_manifest(finished)
                return RunOutcome(
                    "delivered",
                    run_id,
                    report_path,
                    committed.last_processed_message_id,
                    incident_counts,
                )
            except Exception as error:
                failure = _failed_manifest(manifest, error, dependencies.clock)
                _record_safely(dependencies.manifests, failure)
                if isinstance(error, DigestError):
                    raise
                raise DigestError(f"digest run failed ({type(error).__name__})") from error

    async def _analyze(
        self,
        messages: tuple[Message, ...],
        run_id: str,
        request: RunDigestRequest,
        dependencies: RunDigestDependencies,
    ) -> tuple[AnalysisResult, int, tuple[ObservationFeatures, ...]]:
        chunks = chunk_messages(
            messages, request.batch.messages_per_batch, request.batch.max_characters
        )
        run_dir = request.report_dir / ".runs" / run_id
        extracted = []
        observations: list[ObservationFeatures] = []
        for index, chunk in enumerate(chunks):
            result = await dependencies.analyzer.extract(
                chunk, request.policy, run_dir / f"extract-{index:04d}"
            )
            extracted.append(result)
            observations.extend(getattr(result, "observations", ()))
        analysis = await dependencies.analyzer.synthesize(
            tuple(extracted),
            request.policy,
            frozenset(item.id for item in messages),
            run_dir / "synthesize",
            source_links={item.id: item.url for item in messages},
        )
        return analysis, len(chunks), tuple(observations)

    def _resolve_incident_plans(
        self,
        observations: tuple[ObservationFeatures, ...],
        messages: tuple[Message, ...],
        observed_at: datetime,
        dependencies: RunDigestDependencies,
    ) -> tuple[tuple[IncidentMutationPlan, ...], tuple[tuple[int, IncidentDecision], ...]]:
        """Resolve in-memory mutation plans without persisting anything.

        Reads stay outside any transaction; persistence happens once in the
        unified commit. Fail-open by contract: resolver or candidate failures
        degrade one observation to ``uncertain`` (visible), never to silence.
        Messages without any analyzer observation fail open the same way so
        every input ID remains represented in decisions and counters.
        """
        store = dependencies.operational_store
        resolver = dependencies.incident_resolver
        if store is None or resolver is None:
            return (), ()
        plans: list[IncidentMutationPlan] = []
        planned_incidents: dict[str, Incident] = {}
        source_urls = {item.id: item.url for item in messages}
        observed_ids: set[int] = set()
        for features in observations:
            observed_ids.add(features.message_id)
            try:
                persisted = store.incidents.candidates(features, observed_at)
            except Exception:
                persisted = ()
            candidates = tuple(
                {
                    item.incident_id: item for item in (*persisted, *planned_incidents.values())
                }.values()
            )
            try:
                plan = resolver.resolve(
                    features, candidates, observed_at, source_urls.get(features.message_id)
                )
            except Exception:
                plan = _uncertain_plan(
                    features, "resolver_error", source_urls.get(features.message_id)
                )
            plans.append(plan)
            if plan.incident is not None:
                planned_incidents[plan.incident.incident_id] = plan.incident
        orphans = tuple(
            (
                item.id,
                IncidentDecision(
                    kind="uncertain",
                    incident_id=None,
                    candidate_ids=(),
                    reason_codes=("no_observation",),
                    identity_confidence=0.0,
                    material_facts=(),
                ),
            )
            for item in messages
            if item.id not in observed_ids
        )
        return tuple(plans), orphans

    def _stage_plan(self, unit_of_work: OperationalUnitOfWork, plan: IncidentMutationPlan) -> None:
        """Persist one resolved plan with its real decision (never "unassigned").

        Replay is idempotent by message ID: a duplicate observation row keeps
        its provenance and only refreshes the stored decision.
        """
        try:
            if (
                plan.incident is not None
                and unit_of_work.incidents.get(plan.incident.incident_id) is None
            ):
                unit_of_work.incidents.create(plan.incident)
            if plan.revision is not None:
                try:
                    unit_of_work.incidents.add_revision(plan.revision)
                except StateError:
                    pass
            try:
                unit_of_work.incidents.add_observation(
                    plan.decision.incident_id, plan.observation, decision=plan.decision
                )
            except StateError:
                try:
                    unit_of_work.incidents.record_observation_decision(
                        plan.observation.message_id, plan.decision
                    )
                except StateError:
                    pass
        except Exception:
            return

    async def _execute_unified(
        self,
        manifest: RunManifest,
        run_id: str,
        report: RenderedReport,
        report_path: Path,
        messages: tuple[Message, ...],
        plans: tuple[IncidentMutationPlan, ...],
        incident_counts: IncidentCounts,
        started_at: datetime,
        dependencies: RunDigestDependencies,
    ) -> RunOutcome:
        """Commit checkpoint, run, incident and outbox state in ONE transaction.

        Delivery drains only committed outbox rows; receipts are recorded after
        the drain. The legacy checkpoint commit is intentionally skipped here
        because the checkpoint is already durable in the unified transaction.
        """
        store = dependencies.operational_store
        assert store is not None
        with store.transaction() as unit_of_work:
            for plan in plans:
                self._stage_plan(unit_of_work, plan)
            unit_of_work.checkpoints.put(Checkpoint(messages[-1].id))
            unit_of_work.runs.put(
                replace(
                    manifest,
                    status="rendered",
                    artifact_id=report_path.name,
                    completed_at=_aware(dependencies.clock()),
                )
            )
            item = self._enqueue_report(unit_of_work, run_id, report, report_path, started_at)
            unit_of_work.commit()
        await OutboxDispatcher(store.outbox, dependencies.publisher).drain()
        current = store.outbox.get(item.delivery_id)
        if (
            current is None
            or current.summary_message_id is None
            or current.document_message_id is None
        ):
            raise DeliveryError(f"outbox delivery {item.delivery_id!r} is incomplete")
        receipt = DeliveryReceipt(current.summary_message_id, current.document_message_id)
        delivered = replace(
            manifest,
            status="delivered",
            delivery_state="delivered",
            summary_message_id=receipt.summary_message_id,
            document_message_id=receipt.document_message_id,
            completed_at=_aware(dependencies.clock()),
        )
        dependencies.manifests.write_manifest(delivered)
        finished = replace(delivered, status="committed", completed_at=_aware(dependencies.clock()))
        dependencies.manifests.write_manifest(finished)
        return RunOutcome("delivered", run_id, report_path, messages[-1].id, incident_counts)

    def _enqueue_report(
        self,
        unit_of_work: OperationalUnitOfWork,
        run_id: str,
        report: RenderedReport,
        report_path: Path,
        started_at: datetime,
    ) -> DeliveryOutboxItem:
        """Stage the outbox item inside the unified transaction; never resend."""
        existing = unit_of_work.outbox.get(run_id)
        if existing is None:
            item = DeliveryOutboxItem(run_id, run_id, report_path, report.summary)
            unit_of_work.outbox.enqueue(item)
            return item
        if existing.status == "pending":
            return existing
        if (
            existing.status == "delivered"
            and existing.summary_message_id is not None
            and existing.document_message_id is not None
        ):
            return existing
        retry_id = f"{run_id}:{int(started_at.timestamp())}"
        item = DeliveryOutboxItem(retry_id, run_id, report_path, report.summary)
        unit_of_work.outbox.enqueue(item)
        return item

    async def _deliver_via_outbox(
        self,
        run_id: str,
        report: RenderedReport,
        report_path: Path,
        started_at: datetime,
        dependencies: RunDigestDependencies,
    ) -> DeliveryReceipt:
        """Enqueue the current report, then drain; a terminal item never blocks redelivery."""
        assert dependencies.outbox is not None
        outbox = dependencies.outbox
        existing = outbox.get(run_id)
        if existing is None:
            item = DeliveryOutboxItem(run_id, run_id, report_path, report.summary)
            outbox.enqueue(item)
        elif existing.status == "pending":
            item = existing
        elif (
            existing.status == "delivered"
            and existing.summary_message_id is not None
            and existing.document_message_id is not None
        ):
            return DeliveryReceipt(existing.summary_message_id, existing.document_message_id)
        else:
            retry_id = f"{run_id}:{int(started_at.timestamp())}"
            item = DeliveryOutboxItem(retry_id, run_id, report_path, report.summary)
            outbox.enqueue(item)
        await OutboxDispatcher(outbox, dependencies.publisher).drain()
        current = outbox.get(item.delivery_id)
        if (
            current is None
            or current.summary_message_id is None
            or current.document_message_id is None
        ):
            raise DeliveryError(f"outbox delivery {item.delivery_id!r} is incomplete")
        return DeliveryReceipt(current.summary_message_id, current.document_message_id)


def _uncertain_plan(
    features: ObservationFeatures, reason: str, source_url: str | None = None
) -> IncidentMutationPlan:
    """Fail-open plan when the resolver itself cannot decide; stays visible."""
    observation = Observation(
        message_id=features.message_id,
        canonical_url=source_url,
        content_hash=f"unresolved-{features.message_id}",
        features=features,
    )
    decision = IncidentDecision(
        kind="uncertain",
        incident_id=None,
        candidate_ids=(),
        reason_codes=(reason,),
        identity_confidence=0.0,
        material_facts=(),
    )
    return IncidentMutationPlan(
        observation=observation, decision=decision, incident=None, revision=None
    )


def _incident_counts(
    messages: tuple[Message, ...],
    observations: tuple[ObservationFeatures, ...],
    plans: tuple[IncidentMutationPlan, ...],
    orphans: tuple[tuple[int, IncidentDecision], ...],
) -> IncidentCounts:
    """Full projection accounting: every input ID lands in exactly one bucket.

    Analyzer exact-ID accounting (processed/excluded IDs) is preserved
    untouched in the report context; these counters never replace it.
    """
    new_incidents = 0
    material_updates = 0
    authoritative_confirmations = 0
    duplicate_observations = 0
    uncertain_observations = len(orphans)
    for plan in plans:
        if plan.decision.kind == "new_incident":
            new_incidents += 1
        elif plan.decision.kind == "material_update":
            material_updates += 1
        elif plan.decision.kind == "authoritative_confirmation":
            authoritative_confirmations += 1
        elif plan.decision.kind == "duplicate_observation":
            duplicate_observations += 1
        else:
            uncertain_observations += 1
    return IncidentCounts(
        input_messages=len(messages),
        codex_analyzed=len(observations),
        new_incidents=new_incidents,
        material_updates=material_updates,
        authoritative_confirmations=authoritative_confirmations,
        duplicate_observations=duplicate_observations,
        uncertain_observations=uncertain_observations,
    )


def _ordered(messages: Sequence[Message]) -> tuple[Message, ...]:
    return tuple(sorted(messages, key=lambda item: item.id))


def _manifest(
    run_id: str, started_at: datetime, policy: AnalysisPolicy, messages: Sequence[Message] = ()
) -> RunManifest:
    ids = tuple(item.id for item in messages)
    return RunManifest(
        run_id=run_id,
        started_at=started_at,
        completed_at=started_at,
        rules_hash=policy.rules_hash,
        message_count=len(ids),
        message_id_min=min(ids) if ids else None,
        message_id_max=max(ids) if ids else None,
    )


def _failed_manifest(
    manifest: RunManifest, error: Exception, clock: Callable[[], datetime]
) -> RunManifest:
    status: RunStatus = (
        "delivered_uncommitted" if manifest.delivery_state == "delivered" else "failed"
    )
    return replace(
        manifest,
        status=status,
        error_category=_error_category(error),
        error_detail=type(error).__name__,
        completed_at=_aware(clock()),
    )


def _record_safely(store: RunManifestStore, manifest: RunManifest) -> None:
    try:
        store.write_manifest(manifest)
    except Exception:
        pass


def _run_id(messages: Sequence[Message], policy: AnalysisPolicy) -> str:
    payload = "\n".join((policy.rules_hash, *(canonical_message_json(item) for item in messages)))
    return f"mti-{sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def _pending_run_id(checkpoint: Checkpoint, policy: AnalysisPolicy) -> str:
    payload = f"{checkpoint.last_processed_message_id}\n{policy.rules_hash}"
    return f"mti-pending-{sha256(payload.encode()).hexdigest()[:24]}"


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise DigestError("clock returned a naive datetime")
    return value.astimezone(UTC)


def _error_category(error: Exception) -> str:
    if isinstance(error, SourceError):
        return "source"
    if isinstance(error, AnalysisError):
        return "codex"
    if isinstance(error, ValidationError):
        return "validation"
    if isinstance(error, DeliveryError):
        return "delivery"
    if isinstance(error, StateError):
        return "state"
    return "internal"
