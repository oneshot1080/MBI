"""The stateless application operation for one durable digest run."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from mti_digest.application.incident_ports import (
    DeliveryOutboxRepository,
    OperationalStore,
    OperationalUnitOfWork,
)
from mti_digest.application.incidents import IncidentResolver
from mti_digest.application.outbox import OutboxDispatcher
from mti_digest.application.ports import (
    Analyzer,
    CheckpointStore,
    MessageSource,
    ReportPublisher,
    ReportRenderer,
    ReportStore,
    RunLockFactory,
    RunManifestStore,
)
from mti_digest.application.stages import canonical_message_json, chunk_messages
from mti_digest.domain.incidents import DeliveryOutboxItem, ObservationFeatures
from mti_digest.domain.models import (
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
from mti_digest.errors import (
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
                if not request.dry_run:
                    self._stage_incidents(observations, started_at, dependencies)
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
                    return RunOutcome("dry_run", run_id, report_path, messages[-1].id)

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
                    "delivered", run_id, report_path, committed.last_processed_message_id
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

    def _stage_incidents(
        self,
        observations: tuple[ObservationFeatures, ...],
        observed_at: datetime,
        dependencies: RunDigestDependencies,
    ) -> None:
        """Resolve and persist shadow incident decisions without touching the report.

        Fail-open by contract: any resolver or store failure skips shadow
        bookkeeping so no message is ever lost. Replay is idempotent because
        observation rows are keyed by message ID and incident/revision IDs are
        deterministic functions of the message ID.
        """
        store = dependencies.operational_store
        resolver = dependencies.incident_resolver
        if store is None or resolver is None:
            return
        try:
            with store.transaction() as unit_of_work:
                for features in observations:
                    self._stage_one_observation(unit_of_work, resolver, features, observed_at)
                unit_of_work.commit()
        except Exception:
            return

    def _stage_one_observation(
        self,
        unit_of_work: OperationalUnitOfWork,
        resolver: IncidentResolver,
        features: ObservationFeatures,
        observed_at: datetime,
    ) -> None:
        try:
            candidates = unit_of_work.incidents.candidates(features, observed_at)
            plan = resolver.resolve(features, candidates, observed_at)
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
                unit_of_work.incidents.add_observation(plan.decision.incident_id, plan.observation)
            except StateError:
                pass
        except Exception:
            return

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
