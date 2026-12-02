"""The stateless application operation for one durable digest run."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlparse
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
from mbi.application.publishing.ports import (
    AutoReportDispatcherProtocol,
    AutoReportEvent,
    TelegramNotifierProtocol,
    ThreatIntelEnricherProtocol,
)
from mbi.application.stages import MessageChunk, canonical_message_json, chunk_messages
from mbi.application.x_preprocess import (
    ClusterSeed,
    PreprocessDecision,
    extract_catalog_terms,
    preprocess_batch,
    to_synthetic_message,
)
from mbi.domain.incidents import (
    DeliveryOutboxItem,
    Incident,
    IncidentCounts,
    IncidentDecision,
    IncidentMutationPlan,
    Observation,
    ObservationFeatures,
    RuleIncidentDecision,
)
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    BatchWindow,
    Checkpoint,
    ChunkResult,
    DeliveryReceipt,
    Message,
    RenderedReport,
    ReportContext,
    RunManifest,
    RunOutcome,
    RunTelemetry,
)
from mbi.errors import (
    AnalysisError,
    DeliveryError,
    DigestError,
    SourceError,
    StateError,
    ValidationError,
)

logger = logging.getLogger("mbi.application.run_digest")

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


def _json_projection(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _json_projection(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_json_projection(item) for item in value]
    return value


def _merge_analysis_results(results: tuple[AnalysisResult, ...]) -> AnalysisResult:
    if not results:
        return AnalysisResult((), "no findings")
    return AnalysisResult(
        findings=tuple(item for result in results for item in result.findings),
        summary="\n\n".join(result.summary for result in results if result.summary),
        duplicate_groups=tuple(item for result in results for item in result.duplicate_groups),
        processed_message_ids=tuple(dict.fromkeys(
            item for result in results for item in result.processed_message_ids
        )),
        excluded_message_ids=tuple(dict.fromkeys(
            item for result in results for item in result.excluded_message_ids
        )),
    )


_SUMMARY_PRIORITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}


def _attach_finding_summaries(
    plans: tuple[IncidentMutationPlan, ...], analysis: AnalysisResult
) -> tuple[IncidentMutationPlan, ...]:
    """Keep the strongest synthesized summary with its source observation."""
    summaries: dict[int, tuple[int, str]] = {}
    for finding in analysis.findings:
        summary = finding.summary.strip()
        if not summary:
            continue
        rank = _SUMMARY_PRIORITY_RANK.get(finding.priority.casefold(), 0)
        for reference in finding.source_refs:
            existing = summaries.get(reference.message_id)
            if existing is None or rank > existing[0]:
                summaries[reference.message_id] = (rank, summary)
    return tuple(
        replace(plan, observation=replace(
            plan.observation,
            canonical_summary=summaries[plan.observation.message_id][1],
        ))
        if plan.observation.message_id in summaries else plan
        for plan in plans
    )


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
    emit_batch_report: bool = True
    pipeline_version: str = "0.1.0"
    incident_mode: str = "shadow"
    policy_loader: Callable[[int], AnalysisPolicy] | None = None
    fetch_limit: int | None = None
    analysis_max_parallel_chunks: int = 0
    profile_id: str = ""
    preprocessor: str = "none"
    dedup_window_hours: int = 48
    dedup_similarity_threshold: float = 0.62
    negative_sample_rate: float = 0.12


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
    enricher: ThreatIntelEnricherProtocol | None = None
    auto_report: AutoReportDispatcherProtocol | None = None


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
                if (
                    request.emit_batch_report
                    and dependencies.outbox is not None
                    and not request.dry_run
                ):
                    await OutboxDispatcher(dependencies.outbox, dependencies.publisher).drain()
                raw_messages = (
                    _ordered(request.messages)
                    if request.messages is not None
                    else _ordered(
                        await dependencies.source.fetch_after(
                            checkpoint, limit=request.fetch_limit
                        )
                    )
                )
                if not raw_messages:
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

                checkpoint_message_id = raw_messages[-1].id
                preprocess_decisions: tuple[PreprocessDecision, ...] = ()
                analysis_messages = raw_messages
                pre_filter_dups = 0
                if request.preprocessor == "x_mti_news":
                    preprocess_decisions = self._preprocess_x_messages(
                        raw_messages, request, dependencies
                    )
                    pre_filter_dups = sum(
                        1 for d in preprocess_decisions if d.action == "dedup_skip"
                    )
                    analysis_messages = tuple(
                        to_synthetic_message(d)
                        for d in preprocess_decisions
                        if d.action == "send_to_llm"
                    )

                run_id = _run_id(raw_messages, request.policy)
                manifest = _manifest(run_id, started_at, request.policy, raw_messages)
                dependencies.manifests.write_manifest(manifest)
                if analysis_messages:
                    telemetry_before = _telemetry_snapshot(dependencies.analyzer)
                    analysis_started = time.monotonic()
                    try:
                        analysis, chunk_count, observations, policies_by_message = (
                            await self._analyze(
                                analysis_messages, run_id, request, dependencies
                            )
                        )
                    finally:
                        manifest = replace(
                            manifest,
                            telemetry=_telemetry_delta(
                                telemetry_before,
                                _telemetry_snapshot(dependencies.analyzer),
                                int((time.monotonic() - analysis_started) * 1000),
                            ),
                        )
                    plans, orphan_decisions = self._resolve_incident_plans(
                        observations,
                        analysis_messages,
                        started_at,
                        dependencies,
                        policies_by_message,
                    )
                    plans = _attach_finding_summaries(plans, analysis)
                    incident_counts = _incident_counts(
                        analysis_messages, observations, plans, orphan_decisions
                    )
                    if pre_filter_dups:
                        incident_counts = replace(
                            incident_counts,
                            pre_filter_exact_duplicates=(
                                incident_counts.pre_filter_exact_duplicates + pre_filter_dups
                            ),
                        )
                else:
                    analysis = AnalysisResult(
                        (),
                        "all items filtered or deduplicated by preprocessor",
                        processed_message_ids=(),
                    )
                    chunk_count = 0
                    plans = ()
                    orphan_decisions = ()
                    policies_by_message = {}
                    incident_counts = IncidentCounts(
                        input_messages=len(raw_messages),
                        pre_filter_exact_duplicates=pre_filter_dups,
                    )

                manifest = replace(
                    manifest,
                    status="analyzed",
                    chunk_count=chunk_count,
                    completed_at=_aware(dependencies.clock()),
                )
                dependencies.manifests.write_manifest(manifest)
                if not request.emit_batch_report:
                    if request.dry_run:
                        finished = replace(
                            manifest, status="dry_run", completed_at=_aware(dependencies.clock())
                        )
                        dependencies.manifests.write_manifest(finished)
                        return RunOutcome(
                            "dry_run", run_id, checkpoint=checkpoint_message_id,
                            incident_counts=incident_counts,
                        )
                    if dependencies.operational_store is not None:
                        return await self._execute_unified(
                            manifest, run_id, None, None, analysis_messages, plans, incident_counts,
                            started_at, request.policy, policies_by_message, dependencies,
                            checkpoint_message_id=checkpoint_message_id,
                            preprocess_decisions=preprocess_decisions,
                        )
                    committed = dependencies.checkpoints.commit(Checkpoint(checkpoint_message_id))
                    finished = replace(
                        manifest, status="committed", completed_at=_aware(dependencies.clock())
                    )
                    dependencies.manifests.write_manifest(finished)
                    return RunOutcome("committed", run_id, checkpoint=committed.last_processed_message_id,
                                      incident_counts=incident_counts)
                report = dependencies.renderer.render(
                    analysis,
                    ReportContext(
                        processed_ids=analysis.processed_message_ids
                        or tuple(item.id for item in analysis_messages),
                        excluded_ids=analysis.excluded_message_ids,
                        local_time=started_at,
                        timezone=request.timezone,
                        rules_hash=request.policy.rules_hash,
                        pipeline_version=request.pipeline_version,
                        run_id=run_id,
                        priority_ranks=request.policy.priorities,
                        read_ids=tuple(item.id for item in analysis_messages),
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
                        "dry_run", run_id, report_path, checkpoint_message_id, incident_counts
                    )

                if dependencies.operational_store is not None:
                    return await self._execute_unified(
                        manifest,
                        run_id,
                        report,
                        report_path,
                        analysis_messages,
                        plans,
                        incident_counts,
                        started_at,
                        request.policy,
                        policies_by_message,
                        dependencies,
                        checkpoint_message_id=checkpoint_message_id,
                        preprocess_decisions=preprocess_decisions,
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
                committed = dependencies.checkpoints.commit(Checkpoint(checkpoint_message_id))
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
    ) -> tuple[AnalysisResult, int, tuple[ObservationFeatures, ...], Mapping[int, AnalysisPolicy]]:
        chunks = chunk_messages(
            messages, request.batch.messages_per_batch, request.batch.max_characters
        )
        run_dir = request.report_dir / ".runs" / run_id
        parallel_limit = request.analysis_max_parallel_chunks
        semaphore = asyncio.Semaphore(parallel_limit) if parallel_limit > 0 else None
        extracted: list[tuple[ChunkResult, AnalysisPolicy]] = []
        observations: list[ObservationFeatures] = []
        policies_by_message: dict[int, AnalysisPolicy] = {}

        if dependencies.operational_store is not None and hasattr(dependencies.analyzer, "set_active_context_digest"):
            digest_fn = getattr(dependencies.operational_store.incidents, "active_context_digest", None)
            if callable(digest_fn):
                try:
                    dependencies.analyzer.set_active_context_digest(digest_fn())
                except Exception:
                    pass

        async def extract_chunk(index: int, chunk: MessageChunk) -> tuple[ChunkResult, AnalysisPolicy]:
            policy = request.policy_loader(index) if request.policy_loader is not None else request.policy
            batch_dir = run_dir / f"extract-{index:04d}"
            batch_dir.mkdir(parents=True, exist_ok=True)
            (batch_dir / "policy-snapshot.json").write_text(
                json.dumps(_json_projection(policy.projection()), sort_keys=True),
                encoding="utf-8",
            )
            if semaphore is None:
                result = await dependencies.analyzer.extract(chunk, policy, batch_dir)
                return result, policy
            async with semaphore:
                result = await dependencies.analyzer.extract(chunk, policy, batch_dir)
            return result, policy

        if len(chunks) > 1:
            # Prime provider KV cache with chunk 0 before fanning out remaining chunks.
            extracted.append(await extract_chunk(0, chunks[0]))
            extracted.extend(
                await asyncio.gather(
                    *(extract_chunk(index, chunk) for index, chunk in enumerate(chunks[1:], start=1))
                )
            )
        elif chunks:
            extracted.append(await extract_chunk(0, chunks[0]))
        for result, policy in extracted:
            observations.extend(getattr(result, "observations", ()))
            if request.policy_loader is not None:
                for observation in getattr(result, "observations", ()):
                    policies_by_message[observation.message_id] = policy
        grouped: dict[str, tuple[AnalysisPolicy, list[ChunkResult]]] = {}
        for result, policy in extracted:
            grouped.setdefault(policy.rules_hash, (policy, []))[1].append(result)
        analyses = []
        for policy, results in grouped.values():
            expected_ids = frozenset(
                message_id for result in results for message_id in getattr(result, "message_ids", ())
            )
            if request.emit_batch_report:
                analyses.append(await dependencies.analyzer.synthesize(
                    tuple(results), policy, expected_ids, run_dir / "synthesize" / policy.rules_hash,
                    source_links={item.id: item.url for item in messages if item.id in expected_ids},
                ))
            else:
                analyses.append(AnalysisResult((), "", processed_message_ids=tuple(sorted(expected_ids))))
        analysis = _merge_analysis_results(tuple(analyses))
        return analysis, len(chunks), tuple(observations), policies_by_message

    def _resolve_incident_plans(
        self,
        observations: tuple[ObservationFeatures, ...],
        messages: tuple[Message, ...],
        observed_at: datetime,
        dependencies: RunDigestDependencies,
        policies_by_message: Mapping[int, AnalysisPolicy],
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
        planned_by_rule: dict[str, dict[str, Incident]] = {}
        source_urls = {item.id: item.url for item in messages}
        source_times = {item.id: item.timestamp for item in messages}
        observed_ids: set[int] = set()
        for features in observations:
            observed_ids.add(features.message_id)
            feature_observed_at = source_times.get(features.message_id, observed_at)
            shadow_candidates: tuple[Incident, ...] = ()
            try:
                snapshot = policies_by_message.get(features.message_id)
                active_resolver = resolver.for_snapshot(snapshot) if snapshot is not None else resolver
                features = active_resolver.populate_rule_identities(features, observed_at=feature_observed_at)
                if features.matched_rule_ids:
                    feature_stable_ids = {
                        v.strip().upper() for v in features.identifiers
                        if v and not v.strip().upper().endswith("XXXX")
                    }
                    extra_planned = tuple(
                        inc for inc in planned_incidents.values()
                        if any(k.strip().upper() in feature_stable_ids for k in inc.identity_keys)
                    )
                    raw_by_rule = {
                        rule_id: store.incidents.candidates(
                            features, feature_observed_at, rule_id,
                            identity_fields=active_resolver.identity_fields(rule_id),
                            identity_key_groups=active_resolver.identity_key_groups(rule_id),
                        )
                        for rule_id in dict.fromkeys(features.matched_rule_ids)
                    }
                    shared_strong_keys = {
                        *feature_stable_ids,
                        *(m.strip().upper() for m in features.malware if m and len(m.strip()) >= 4),
                        *(a.strip().upper() for a in features.actors if a and len(a.strip()) >= 4),
                    }
                    shared_persisted = tuple({
                        item.incident_id: item
                        for rows in raw_by_rule.values()
                        for item in rows
                        if shared_strong_keys and any(k.strip().upper() in shared_strong_keys for k in item.identity_keys)
                    }.values())
                    candidates_by_rule = {
                        rule_id: tuple({item.incident_id: item for item in (
                            *raw_by_rule[rule_id],
                            *shared_persisted,
                            *planned_by_rule.get(rule_id, {}).values(),
                            *extra_planned,
                        )}.values())
                        for rule_id in dict.fromkeys(features.matched_rule_ids)
                    }
                    rule_plans = active_resolver.resolve_rules(
                        features, candidates_by_rule, feature_observed_at,
                        source_urls.get(features.message_id),
                    )
                    plan = self._combine_rule_plans(rule_plans)
                    shadow_candidates = tuple({item.incident_id: item for rows in candidates_by_rule.values() for item in rows}.values())
                else:
                    persisted = store.incidents.candidates(features, feature_observed_at)
                    candidates = tuple({
                        item.incident_id: item for item in (*persisted, *planned_incidents.values())
                    }.values())
                    shadow_candidates = candidates
                    if candidates:
                        plan = active_resolver.resolve(
                            features, candidates, feature_observed_at, source_urls.get(features.message_id)
                        )
                        if plan.decision.kind == "new_incident":
                            if features.filtered_by:
                                plan = _excluded_plan(
                                    features,
                                    "gatekeeper_filtered",
                                    source_urls.get(features.message_id),
                                )
                            elif not _has_security_signals(features):
                                plan = _excluded_plan(
                                    features, "non_security_noise", source_urls.get(features.message_id)
                                )
                            else:
                                plan = _uncertain_plan(
                                    features, "no_rule_match", source_urls.get(features.message_id)
                                )
                    else:
                        if features.filtered_by:
                            plan = _excluded_plan(
                                features,
                                "gatekeeper_filtered",
                                source_urls.get(features.message_id),
                            )
                        elif not _has_security_signals(features):
                            plan = _excluded_plan(
                                features, "non_security_noise", source_urls.get(features.message_id)
                            )
                        else:
                            plan = _uncertain_plan(
                                features, "no_rule_match", source_urls.get(features.message_id)
                            )
            except Exception:
                plan = _uncertain_plan(
                    features, "resolver_error", source_urls.get(features.message_id)
                )
            from mbi.domain.incident_quality import shadow_identity
            shadow = shadow_identity(features, shadow_candidates)
            plan = replace(plan, observation=replace(plan.observation, published_at=source_times.get(features.message_id), identity_shadow=shadow))
            plans.append(plan)
            if plan.incident is not None:
                planned_incidents[plan.incident.incident_id] = plan.incident
            for subplan in plan.per_rule_plans or (plan,):
                for rule_decision in subplan.rule_decisions:
                    decision_incident_id = rule_decision.incident_id
                    target_inc = (
                        subplan.incident
                        or plan.incident
                        or (
                            planned_incidents.get(decision_incident_id)
                            if decision_incident_id is not None
                            else None
                        )
                    )
                    if target_inc is not None:
                        _remember_planned_incident(planned_by_rule, rule_decision, target_inc)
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

    @staticmethod
    def _combine_rule_plans(rule_plans: tuple[IncidentMutationPlan, ...]) -> IncidentMutationPlan:
        if not rule_plans:
            raise ValueError("matched rules produced no plans")
        rank: dict[str, float] = {
            "uncertain": 0.0,
            "new_incident": 1.0,
            "duplicate_observation": 2.0,
            "authoritative_confirmation": 3.0,
            "material_update": 4.0,
        }

        def _plan_score(item: IncidentMutationPlan) -> tuple[float, float]:
            base = rank.get(item.decision.kind, -1.0)
            if (
                item.decision.kind == "uncertain"
                and item.decision.candidate_ids
                and item.decision.identity_confidence >= 0.95
            ):
                base = 1.5
            return (base, item.decision.identity_confidence)

        selected = max(rule_plans, key=_plan_score)
        selected_target_id = selected.decision.incident_id
        merged_incident = selected.incident
        if merged_incident is not None and selected_target_id is not None:
            same_target_incidents = [
                p.incident
                for p in rule_plans
                if p.incident is not None and p.incident.incident_id == selected_target_id
            ]
            if len(same_target_incidents) > 1:
                combined_keys: list[str] = []
                seen_keys: set[str] = set()
                for inc in (merged_incident, *same_target_incidents):
                    for k in inc.identity_keys:
                        norm = k.strip().upper()
                        if norm and norm not in seen_keys:
                            seen_keys.add(norm)
                            combined_keys.append(k)
                facts_by_key = {
                    (f.type.strip().lower(), " ".join(f.value.strip().split()), f.claim_status.strip().lower()): f
                    for inc in (merged_incident, *same_target_incidents)
                    for f in inc.current_facts
                }
                merged_incident = replace(
                    merged_incident,
                    first_seen_at=min(inc.first_seen_at for inc in same_target_incidents),
                    last_seen_at=max(inc.last_seen_at for inc in same_target_incidents),
                    identity_keys=tuple(combined_keys),
                    current_facts=tuple(sorted(facts_by_key.values(), key=lambda f: (f.type.strip().lower(), f.value.strip(), f.claim_status.strip().lower()))),
                )
        adjusted_rule_plans = []
        for plan in rule_plans:
            if plan.decision.kind == "new_incident" and selected.decision.kind != "new_incident":
                remapped_decisions = tuple(
                    replace(rd, incident_id=selected_target_id)
                    for rd in plan.rule_decisions
                )
                adjusted_rule_plans.append(replace(plan, incident=None, rule_decisions=remapped_decisions))
            elif (
                merged_incident is not None
                and plan.incident is not None
                and plan.incident.incident_id == selected_target_id
            ):
                adjusted_rule_plans.append(replace(plan, incident=merged_incident))
            else:
                adjusted_rule_plans.append(plan)

        decision = replace(
            selected.decision,
            candidate_ids=tuple(sorted({cid for item in rule_plans for cid in item.decision.candidate_ids})),
            reason_codes=tuple(sorted({reason for item in rule_plans for reason in item.decision.reason_codes})),
            identity_confidence=max(item.decision.identity_confidence for item in rule_plans),
            material_facts=tuple(
                {
                    (f.type.strip().lower(), " ".join(f.value.strip().split()), f.claim_status.strip().lower()): f
                    for item in rule_plans
                    for f in item.decision.material_facts
                }.values()
            ),
        )
        return replace(
            selected,
            incident=merged_incident,
            decision=decision,
            rule_decisions=tuple(item for plan in adjusted_rule_plans for item in plan.rule_decisions),
            per_rule_plans=tuple(adjusted_rule_plans),
        )

    def _stage_plan(self, unit_of_work: OperationalUnitOfWork, plan: IncidentMutationPlan) -> None:
        """Persist one resolved plan with its real decision (never "unassigned").

        Replay is idempotent by message ID: a duplicate observation row keeps
        its provenance and only refreshes the stored decision.
        """
        if plan.decision.incident_id is not None:
            subplans = plan.per_rule_plans or (plan,)
            for subplan in subplans:
                if subplan.incident is not None:
                    existing = unit_of_work.incidents.get(subplan.incident.incident_id)
                    if existing is None:
                        unit_of_work.incidents.create(subplan.incident)
                    else:
                        combined_keys = list(existing.identity_keys)
                        seen_norms = {k.strip().upper() for k in combined_keys}
                        for k in subplan.incident.identity_keys:
                            norm = k.strip().upper()
                            if norm and norm not in seen_norms:
                                seen_norms.add(norm)
                                combined_keys.append(k)
                        merged_facts_map = {
                            (f.type.strip().lower(), " ".join(f.value.strip().split()), f.claim_status.strip().lower()): f
                            for f in (*existing.current_facts, *subplan.incident.current_facts)
                        }
                        merged_inc = replace(
                            subplan.incident,
                            first_seen_at=min(existing.first_seen_at, subplan.incident.first_seen_at),
                            last_seen_at=max(existing.last_seen_at, subplan.incident.last_seen_at),
                            identity_keys=tuple(combined_keys),
                            current_facts=tuple(
                                sorted(
                                    merged_facts_map.values(),
                                    key=lambda f: (f.type.strip().lower(), f.value.strip(), f.claim_status.strip().lower()),
                                )
                            ),
                        )
                        unit_of_work.incidents.update(merged_inc)
                if subplan.revision is not None:
                    unit_of_work.incidents.add_revision(subplan.revision)
        unit_of_work.incidents.add_observation(
            plan.decision.incident_id, plan.observation, decision=plan.decision
        )
        if plan.decision.incident_id is not None:
            subplans = plan.per_rule_plans or (plan,)
            for subplan in subplans:
                if subplan.incident is not None:
                    unit_of_work.incidents.add_source(subplan.incident.incident_id, plan.observation)
        for rule_decision in plan.rule_decisions:
            unit_of_work.incidents.add_rule_decision(rule_decision, plan.observation.message_id)
            if rule_decision.incident_id is not None:
                owner = next((item for item in (plan.per_rule_plans or (plan,)) if any(
                    d.rule_id == rule_decision.rule_id for d in item.rule_decisions
                )), None)
                if owner is not None and owner.incident is not None:
                    unit_of_work.incidents.upsert_rule_state(
                        rule_decision.incident_id, rule_decision.rule_id,
                        owner.incident.first_seen_at, owner.incident.last_seen_at,
                        owner.observation.features.identity_by_rule.get(rule_decision.rule_id, {}),
                    )

    def _preprocess_x_messages(
        self,
        raw_messages: tuple[Message, ...],
        request: RunDigestRequest,
        dependencies: RunDigestDependencies,
    ) -> tuple[PreprocessDecision, ...]:
        """Run deterministic X - MTI News splitting, dedup, and noise filtering."""
        history_seeds: tuple[ClusterSeed, ...] = ()
        if dependencies.operational_store is not None:
            load_seeds = getattr(
                dependencies.operational_store.incidents, "load_recent_cluster_seeds", None
            )
            if callable(load_seeds):
                history_seeds = tuple(load_seeds(hours=request.dedup_window_hours))
        catalog_terms = extract_catalog_terms(request.policy.catalogs)
        return preprocess_batch(
            raw_messages,
            profile_id=request.profile_id or "x-mti-news",
            history_seeds=history_seeds,
            similarity_threshold=request.dedup_similarity_threshold,
            negative_sample_rate=request.negative_sample_rate,
            catalog_terms=catalog_terms,
        )

    async def _execute_unified(
        self,
        manifest: RunManifest,
        run_id: str,
        report: RenderedReport | None,
        report_path: Path | None,
        messages: tuple[Message, ...],
        plans: tuple[IncidentMutationPlan, ...],
        incident_counts: IncidentCounts,
        started_at: datetime,
        policy: AnalysisPolicy,
        policies_by_message: Mapping[int, AnalysisPolicy],
        dependencies: RunDigestDependencies,
        *,
        checkpoint_message_id: int | None = None,
        preprocess_decisions: tuple[PreprocessDecision, ...] = (),
    ) -> RunOutcome:
        """Commit checkpoint, run, incident and outbox state in ONE transaction.

        Delivery drains only committed outbox rows; receipts are recorded after
        the drain. The legacy checkpoint commit is intentionally skipped here
        because the checkpoint is already durable in the unified transaction.
        """
        store = dependencies.operational_store
        if store is None:
            raise RuntimeError("operational_store is not configured")
        effective_checkpoint_id = (
            checkpoint_message_id if checkpoint_message_id is not None else messages[-1].id
        )
        teacher_model = _teacher_model_id(dependencies.analyzer)
        with store.transaction() as unit_of_work:
            snapshots: dict[str, AnalysisPolicy] = {policy.rules_hash: policy}
            snapshots.update({item.rules_hash: item for item in policies_by_message.values()})
            for snapshot_policy in snapshots.values():
                unit_of_work.incidents.save_policy_snapshot(
                    snapshot_policy.rules_hash,
                    json.dumps(_json_projection(snapshot_policy.projection()), sort_keys=True),
                )
            save_raw = getattr(unit_of_work.incidents, "save_raw_message", None)
            if save_raw is not None:
                for message in messages:
                    save_raw(message)
            save_atomic = getattr(unit_of_work.incidents, "save_atomic_item", None)
            if save_atomic is not None:
                for decision in preprocess_decisions:
                    save_atomic(
                        decision,
                        teacher_model_id=teacher_model if decision.action == "send_to_llm" else "",
                    )
            for plan in plans:
                self._stage_plan(unit_of_work, plan)
            unit_of_work.checkpoints.put(Checkpoint(effective_checkpoint_id))
            unit_of_work.runs.put(
                replace(
                    manifest,
                    status="rendered" if report_path is not None else "committed",
                    artifact_id=report_path.name if report_path is not None else None,
                    completed_at=_aware(dependencies.clock()),
                )
            )
            item = (
                self._enqueue_report(unit_of_work, run_id, report, report_path, started_at)
                if report is not None and report_path is not None else None
            )
            unit_of_work.commit()
        if dependencies.publisher is not None and plans:
            await self._dispatch_incident_alerts(plans, dependencies, messages=messages)
        if item is None:
            finished = replace(manifest, status="committed", completed_at=_aware(dependencies.clock()))
            dependencies.manifests.write_manifest(finished)
            return RunOutcome("committed", run_id, checkpoint=effective_checkpoint_id,
                              incident_counts=incident_counts)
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
        return RunOutcome("delivered", run_id, report_path, effective_checkpoint_id, incident_counts)


    async def _dispatch_incident_alerts(  # noqa: C901
        self,
        plans: tuple[IncidentMutationPlan, ...],
        dependencies: RunDigestDependencies,
        messages: Sequence[Message] = (),
    ) -> None:
        """Dispatches real-time Flash Alerts (Critical/Vietnam) and Event Delta alerts.

        Only operates on confirmed incidents that were just persisted.
        Never throws to caller to preserve transactional failure-domain isolation.
        """
        publisher = dependencies.publisher
        if publisher is None or not hasattr(publisher, "send_html"):
            return
        # The publisher is typed as ReportPublisher; the guard above proves the
        # configured adapter also speaks the Telegram notifier protocol.
        notifier = cast(TelegramNotifierProtocol, publisher)

        from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

        realtime_uc = PublishRealtimeIncidentAlertUseCase()
        tracker = getattr(dependencies.operational_store, "alerts", None)
        messages_by_id = {m.id: m for m in messages}

        for plan in plans:
            try:
                subplans = plan.per_rule_plans or (plan,)
                for sub in subplans:
                    incident = sub.incident
                    if incident is None:
                        continue

                    # 1. New Confirmed Incident -> Immediately broadcast structured alert
                    if sub.decision.kind == "new_incident":
                        title = (sub.observation.canonical_summary or "").strip()
                        facts_dict = [
                            {"type": getattr(f, "type", ""), "value": getattr(f, "value", ""), "evidence": list(getattr(f, "evidence", ()) or ())}
                            for f in incident.current_facts
                        ]
                        identities = list(incident.identity_keys)
                        features_list: list[dict[str, Any]] = []
                        matched_rules: list[str] = []
                        if hasattr(sub.observation, "features") and sub.observation.features:
                            payload = _alert_feature_payload(sub.observation.features)
                            matched_rules = list(payload["rules_matched"])
                            features_list.append(payload)
                        if not matched_rules and hasattr(sub, "rule_decisions") and sub.rule_decisions:
                            matched_rules = [r.rule_id for r in sub.rule_decisions if getattr(r, "rule_id", None)]
                        alert = realtime_uc.evaluate_new_incident(
                            incident_id=incident.incident_id,
                            facts=facts_dict,
                            identities=identities,
                            source_link=sub.observation.canonical_url,
                            title=title,
                            features_list=features_list,
                            rules_matched=matched_rules,
                        )
                        enricher = getattr(dependencies, "enricher", None)
                        if (
                            enricher is not None
                            and alert.category == "vulnerability"
                            and alert.vuln_cve
                            and alert.vuln_cve != "Chưa rõ"
                        ):
                            try:
                                cve_list = [c.strip() for c in alert.vuln_cve.split(",") if c.strip()]
                                enriched = await enricher.enrich_identifiers(cve_list)
                                if enriched:
                                    alert = realtime_uc.apply_enrichment(alert, enriched)
                            except Exception as enrich_err:
                                logger.debug(
                                    "[alerts] Enrichment skipped for %s: %s",
                                    incident.incident_id,
                                    enrich_err,
                                )
                        if realtime_uc.should_suppress_new_incident(alert, facts=facts_dict):
                            logger.info(
                                "[alerts] Suppressed non-new / retrospective incident alert %s",
                                incident.incident_id,
                            )
                            continue
                        published = await realtime_uc.execute(alert, notifier, tracker=tracker)
                        logger.info(
                            "[alerts] Published Realtime Alert for new incident %s (%s)",
                            incident.incident_id,
                            alert.category,
                        )
                        if published and dependencies.auto_report is not None:
                            raw_msg = messages_by_id.get(sub.observation.message_id)
                            _maybe_schedule_auto_report(
                                dependencies.auto_report,
                                sub,
                                incident,
                                alert,
                                matched_rules,
                                facts_dict,
                                tracker,
                                raw_text=raw_msg.text if raw_msg is not None else "",
                                raw_url=raw_msg.url if raw_msg is not None else None,
                            )

                    # 2. Existing Incident Updated -> Broadcast concise delta update ("Cập nhật: [<Nhãn>] <delta>")
                    elif sub.decision.kind == "material_update":
                        delta_source_facts = (
                            list(sub.revision.material_facts)
                            if sub.revision and sub.revision.material_facts
                            else list(sub.decision.material_facts)
                        )
                        if not delta_source_facts:
                            continue
                        title = (sub.observation.canonical_summary or "").strip()
                        features_list = []
                        matched_rules = []
                        if hasattr(sub.observation, "features") and sub.observation.features:
                            payload = _alert_feature_payload(sub.observation.features)
                            matched_rules = list(payload["rules_matched"])
                            features_list.append(payload)
                        new_facts_dict = [
                            {"type": getattr(f, "type", ""), "value": getattr(f, "value", ""), "evidence": list(getattr(f, "evidence", ()) or ())}
                            for f in delta_source_facts
                        ]
                        new_fact_keys = {
                            (str(d.get("type", "")).strip().lower(), " ".join(str(d.get("value", "")).strip().split()))
                            for d in new_facts_dict
                        }
                        prev_facts_dict = [
                            {"type": getattr(f, "type", ""), "value": getattr(f, "value", ""), "evidence": list(getattr(f, "evidence", ()) or ())}
                            for f in incident.current_facts
                            if (
                                str(getattr(f, "type", "")).strip().lower(),
                                " ".join(str(getattr(f, "value", "")).strip().split()),
                            )
                            not in new_fact_keys
                        ]
                        identities = list(incident.identity_keys)
                        pub_texts: list[str] = []
                        if tracker is not None and hasattr(tracker, "get_published_texts"):
                            raw_pub = tracker.get_published_texts(incident.incident_id)
                            if isinstance(raw_pub, list):
                                pub_texts = raw_pub
                        all_facts_dict = [*new_facts_dict, *prev_facts_dict]
                        fallback_new = realtime_uc.evaluate_new_incident(
                            incident_id=incident.incident_id,
                            facts=all_facts_dict,
                            identities=identities,
                            source_link=sub.observation.canonical_url,
                            title=title,
                            features_list=features_list,
                            rules_matched=matched_rules,
                        )
                        age_hours = max(
                            0.0,
                            (incident.last_seen_at - incident.first_seen_at).total_seconds() / 3600.0,
                        )
                        update_alert = realtime_uc.evaluate_update(
                            incident_id=incident.incident_id,
                            previous_facts=prev_facts_dict,
                            new_facts=new_facts_dict,
                            identities=identities,
                            source_link=sub.observation.canonical_url,
                            title=title,
                            features_list=features_list,
                            published_texts=pub_texts,
                            fallback_new_alert=fallback_new,
                            incident_age_hours=age_hours,
                        )
                        complete_json = getattr(dependencies.analyzer, "complete_json", None)
                        if update_alert is not None and pub_texts and callable(complete_json):
                            raw_llm_summary = (
                                str(features_list[0].get("summary", "")).strip()
                                if features_list
                                else ""
                            ) or title
                            update_alert = await realtime_uc.refine_update_with_llm(
                                update_alert,
                                published_texts=pub_texts,
                                new_facts=new_facts_dict,
                                raw_new_summary=raw_llm_summary,
                                complete_json=complete_json,
                            )
                        if update_alert is not None:
                            await realtime_uc.execute(update_alert, notifier, tracker=tracker)
                            logger.info(
                                "[alerts] Published Realtime Update Alert for %s",
                                incident.incident_id,
                            )
            except Exception as alert_err:
                logger.warning(
                    "[alerts] Failed to dispatch incident alert for plan %s: %s",
                    plan.decision.incident_id,
                    alert_err,
                )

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
        if dependencies.outbox is None:
            raise RuntimeError("outbox is not configured")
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


_GENERIC_NOISE_TERMS = frozenset({
    "malware", "ransomware", "trojan", "infostealer", "stealer",
    "botnet", "phishing", "virus", "spyware", "backdoor", "rootkit",
    "worm", "c2", "c&c"
})
_CVE_SIGNAL_RE = re.compile(r"CVE-\d{4}-\d{4,7}", re.IGNORECASE)
_ROUNDUP_FACT_TYPES = frozenset({
    "roundup_report",
    "aggregate_report",
    "recap_summary",
    "aggregate_apt_report",
    "threat_report_statistics",
    "weekly_roundup",
})
_NON_SECURITY_FACT_TYPES = frozenset({
    "telemetry_behavior",
    "regulatory_fine",
    "regulatory_proposal",
    "security_feature_change",
    "program_expansion",
    "law_enforcement_action",
    "policy_change",
    "product_update",
    "product_feature",
    "product_integration",
    "service_change",
    "issue_description",
    "incident_cause",
    "tool_introduction",
    "tool_overview",
    "tool_features",
    "defensive_tool",
    "methodology",
    "research_topic",
    "conviction_sentencing",
})


def _has_security_signals(features: ObservationFeatures) -> bool:
    """Return True if observation contains authentic cybersecurity threat indicators."""
    # 1. Explicit rule match always enters incident resolution
    if features.matched_rule_ids:
        return True

    fact_types = {
        str(fact.type or "").strip().lower()
        for fact in features.facts
        if str(fact.type or "").strip()
    }

    # 2. Unmatched roundup / aggregate recaps are noise, even if they list malware names
    if fact_types & _ROUNDUP_FACT_TYPES:
        return False

    # 3. Explicit CVE/GHSA in identifiers
    for ident in features.identifiers:
        u = ident.strip().upper()
        if u.startswith(("CVE-", "GHSA-")):
            return True

    # 4. Fact texts or evidence contain CVE
    for fact in features.facts:
        if _CVE_SIGNAL_RE.search(fact.value or ""):
            return True
        for ev in fact.evidence:
            if _CVE_SIGNAL_RE.search(ev or ""):
                return True

    # 5. Specific malware or threat actors (not generic keywords alone)
    specific_malware = [m for m in features.malware if str(m).strip().lower() not in _GENERIC_NOISE_TERMS]
    if specific_malware or features.actors:
        return True

    # 6. Non-security informational/regulatory/outage/tool news without CVE/malware/actor
    if fact_types & _NON_SECURITY_FACT_TYPES:
        return False

    # 7. Enterprise vendors/products or victims paired with explicit exploitation activity
    if (features.vendors_products or features.victims) and features.exploitation:
        return True

    return False


def _remember_planned_incident(
    planned_by_rule: dict[str, dict[str, Incident]],
    rule_decision: RuleIncidentDecision,
    target_inc: Incident,
) -> None:
    """Index a resolved incident by the id its rule decision points at, never by None."""
    key = rule_decision.incident_id or target_inc.incident_id
    planned_by_rule.setdefault(rule_decision.rule_id, {})[key] = target_inc


def _excluded_plan(
    features: ObservationFeatures, reason: str, source_url: str | None = None
) -> IncidentMutationPlan:
    """Plan for noise / non-security items filtered at gatekeeper."""
    observation = Observation(
        message_id=features.message_id,
        canonical_url=source_url,
        content_hash=f"excluded-{features.message_id}",
        features=features,
    )
    decision = IncidentDecision(
        kind="excluded",
        incident_id=None,
        candidate_ids=(),
        reason_codes=(reason,),
        identity_confidence=0.0,
        material_facts=(),
    )
    return IncidentMutationPlan(
        observation=observation, decision=decision, incident=None, revision=None
    )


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
    excluded_observations = 0
    for plan in plans:
        if plan.decision.kind == "new_incident":
            new_incidents += 1
        elif plan.decision.kind == "material_update":
            material_updates += 1
        elif plan.decision.kind == "authoritative_confirmation":
            authoritative_confirmations += 1
        elif plan.decision.kind == "duplicate_observation":
            duplicate_observations += 1
        elif plan.decision.kind == "excluded":
            excluded_observations += 1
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
        excluded_observations=excluded_observations,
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


def _telemetry_snapshot(analyzer: object) -> Mapping[str, int]:
    probe = getattr(analyzer, "telemetry", None)
    if not callable(probe):
        return {}
    try:
        value = probe()
    except Exception:
        return {}
    if not isinstance(value, Mapping):
        return {}
    return {
        key: counter
        for key, counter in value.items()
        if isinstance(counter, int) and not isinstance(counter, bool)
    }


def _telemetry_delta(
    before: Mapping[str, int], after: Mapping[str, int], duration_ms: int
) -> RunTelemetry:
    def total(key: str) -> int:
        return max(0, after.get(key, 0) - before.get(key, 0))

    return RunTelemetry(
        codex_invocations=total("codex_invocations"),
        analysis_attempts=total("analysis_attempts"),
        prompt_bytes=total("prompt_bytes"),
        input_bytes=total("input_bytes"),
        rules_bytes=total("rules_bytes"),
        schema_bytes=total("schema_bytes"),
        bytes_out=total("bytes_out"),
        gatekeeper_evaluated=total("gatekeeper_evaluated"),
        gatekeeper_filtered=total("gatekeeper_filtered"),
        gatekeeper_hard_passed=total("gatekeeper_hard_passed"),
        duration_ms=max(0, duration_ms),
    )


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


def _alert_feature_payload(feat: object) -> dict[str, Any]:
    """Serialize extracted observation entities into the realtime alert feature dictionary."""
    matched_rules = list(getattr(feat, "matched_rule_ids", ()) or getattr(feat, "rules_matched", ()))
    raw_ibr = getattr(feat, "identity_by_rule", {}) or {}
    return {
        "identifiers": list(getattr(feat, "identifiers", ()) or ()),
        "actors": list(getattr(feat, "actors", ()) or ()),
        "malware": list(getattr(feat, "malware", ()) or ()),
        "victims": list(getattr(feat, "victims", ()) or ()),
        "vendors_products": list(getattr(feat, "vendors_products", ()) or ()),
        "identity_by_rule": {str(k): dict(v) for k, v in raw_ibr.items() if isinstance(v, Mapping)},
        "priority": getattr(feat, "priority", None),
        "rules_matched": matched_rules,
        "tags": list(getattr(feat, "tags", ()) or ()),
        "summary": str(getattr(feat, "summary", "") or "").strip(),
    }


def _teacher_model_id(analyzer: object) -> str:
    direct = getattr(analyzer, "model", None)
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    cfg = getattr(analyzer, "config", None)
    if cfg is not None:
        models = getattr(cfg, "models", None)
        if isinstance(models, Sequence) and models:
            active_idx = getattr(analyzer, "_active_model_index", 0)
            idx = active_idx % len(models) if isinstance(active_idx, int) else 0
            selected = getattr(models[idx], "model", None)
            if isinstance(selected, str) and selected.strip():
                return selected.strip()
        cfg_model = getattr(cfg, "model", None)
        if isinstance(cfg_model, str) and cfg_model.strip():
            return cfg_model.strip()
    return ""


_EXTERNAL_URL_RE = re.compile(r"https?://[^\s<>'\"()\[\]]+")
_TELEGRAM_HOSTS: tuple[str, ...] = ("t.me", "telegram.me", "telegram.org")


def _is_telegram_url(url: str) -> bool:
    host = (urlparse(url.strip()).hostname or "").lower()
    return bool(host) and any(host == item or host.endswith(f".{item}") for item in _TELEGRAM_HOSTS)


def _extract_external_urls(text: str) -> list[str]:
    found: list[str] = []
    for match in _EXTERNAL_URL_RE.findall(text or ""):
        cleaned = match.rstrip(".,;:!?)]}>\"'")
        if cleaned.startswith(("http://", "https://")) and not _is_telegram_url(cleaned):
            found.append(cleaned)
    return list(dict.fromkeys(found))


def _collect_auto_report_urls(
    alert: object,
    sub: IncidentMutationPlan,
    facts_dict: Sequence[Mapping[str, Any]],
    raw_text: str = "",
    raw_url: str | None = None,
) -> tuple[str, ...]:
    urls: list[str] = []
    urls.extend(_extract_external_urls(raw_text))
    for fact in facts_dict:
        if "url" in str(fact.get("type", "")).lower():
            val = str(fact.get("value", "")).strip()
            if val.startswith(("http://", "https://")) and not _is_telegram_url(val):
                urls.append(val)
    for candidate in (
        raw_url,
        getattr(alert, "source_link", None),
        getattr(sub.observation, "canonical_url", None),
    ):
        if isinstance(candidate, str):
            val = candidate.strip()
            if val.startswith(("http://", "https://")) and not _is_telegram_url(val):
                urls.append(val)
    return tuple(dict.fromkeys(urls))


def _maybe_schedule_auto_report(
    dispatcher: AutoReportDispatcherProtocol,
    sub: IncidentMutationPlan,
    incident: Incident,
    alert: object,
    matched_rules: Sequence[str],
    facts_dict: Sequence[Mapping[str, Any]],
    tracker: object,
    *,
    raw_text: str = "",
    raw_url: str | None = None,
) -> None:
    """Build an AutoReportEvent and dispatch non-blocking background report generation."""
    try:
        raw_msg_id = (
            tracker.get_initial_alert_message_id(incident.incident_id)
            if tracker is not None and hasattr(tracker, "get_initial_alert_message_id")
            else 0
        )
        alert_message_id = int(raw_msg_id) if isinstance(raw_msg_id, int) and raw_msg_id > 0 else 0
        norm_rules = [str(r).strip().lower() for r in matched_rules if str(r).strip()]
        rule_id = "vendor-bulletin" if "vendor-bulletin" in norm_rules else (
            norm_rules[0] if norm_rules else str(getattr(alert, "category", "") or "")
        )
        source_urls = _collect_auto_report_urls(
            alert,
            sub,
            facts_dict,
            raw_text=raw_text,
            raw_url=raw_url,
        )
        cves = [
            c.strip()
            for c in str(getattr(alert, "vuln_cve", "") or "").split(",")
            if c.strip() and c.strip() != "Chưa rõ"
        ]
        feat = getattr(sub.observation, "features", None)
        products = tuple(str(x) for x in (getattr(feat, "vendors_products", ()) or ()))
        facts_pairs = tuple(
            (str(f.get("type", "")), str(f.get("value", "")))
            for f in facts_dict
            if str(f.get("value", "")).strip()
        )
        event = AutoReportEvent(
            incident_id=incident.incident_id,
            rule_id=rule_id,
            category=str(getattr(alert, "category", "") or ""),
            title=str(getattr(sub.observation, "canonical_summary", "") or getattr(alert, "summary", "") or ""),
            summary=str(getattr(alert, "summary", "") or ""),
            severity=str(getattr(feat, "priority", None) or getattr(alert, "cvss", "") or ""),
            alert_message_id=alert_message_id,
            source_urls=source_urls,
            cve_ids=tuple(dict.fromkeys(cves)),
            affected_products=products,
            facts=facts_pairs,
            occurred_at=incident.first_seen_at.isoformat(),
        )
        dispatcher.schedule(event)
    except Exception:
        logger.exception("[alerts] Failed scheduling auto-report for %s", incident.incident_id)


def _error_category(error: Exception) -> str:
    if isinstance(error, SourceError):
        return "source"
    if isinstance(error, AnalysisError):
        return "analysis"
    if isinstance(error, ValidationError):
        return "validation"
    if isinstance(error, DeliveryError):
        return "delivery"
    if isinstance(error, StateError):
        return "state"
    return "internal"
