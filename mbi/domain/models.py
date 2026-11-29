"""Provider-neutral values shared by application use cases."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, Protocol, TypeAlias, runtime_checkable
from zoneinfo import ZoneInfo

from mbi.domain.incidents import (
    IncidentCounts,
    IncidentDecision,
    ObservationFeatures,
)
from mbi.domain.profile import ProfileMetadata as ProfileMetadata

JsonScalar: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonScalar | tuple["JsonValue", ...] | Mapping[str, "JsonValue"]


@dataclass(frozen=True, slots=True)
class Message:
    """A provider-independent source message accepted by the digest."""

    id: int
    timestamp: datetime
    text: str
    url: str | None
    media_type: str | None
    reply_to_id: int | None
    forwarded_from: str | None


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """Monotonic source position that may be committed after delivery."""

    last_processed_message_id: int


@dataclass(frozen=True, slots=True)
class DeliveryReceipt:
    """Acknowledgement returned only after a report is delivered."""

    summary_message_id: int | None
    document_message_id: int | None
    external_id: str | None = None


@dataclass(frozen=True, slots=True)
class AnalysisPolicy:
    """Rules projection supplied to an analyzer without provider details."""

    rules_hash: str
    rules: tuple["AnalysisRule", ...] = ()
    catalogs: Mapping[str, JsonValue] = MappingProxyType({})
    priorities: Mapping[str, int] = MappingProxyType({})
    evidence_policy: Mapping[str, JsonValue] = MappingProxyType({})
    prompts: Mapping[str, str] = MappingProxyType({})
    schema_directory: str | None = None

    def projection(self) -> Mapping[str, JsonValue]:
        """Return the immutable provider payload derived from trusted policy values."""
        return MappingProxyType(
            {
                "rules_hash": self.rules_hash,
                "rules": tuple(
                    MappingProxyType(
                        {
                            "id": rule.id,
                            "priority": rule.priority,
                            "description": rule.description,
                            "criteria": rule.criteria,
                            "dedup": rule.dedup,
                            "admission": rule.admission,
                            "attention": rule.attention,
                            "exclusive": rule.exclusive,
                            "category": rule.category,
                        }
                    )
                    for rule in self.rules
                ),
                "catalogs": self.catalogs,
                "priorities": self.priorities,
                "evidence_policy": self.evidence_policy,
                "prompts": self.prompts,
                "schema_directory": self.schema_directory,
            }
        )


@dataclass(frozen=True, slots=True)
class AnalysisRule:
    """One enabled rule supplied to an analysis provider."""

    id: str
    priority: str
    description: str
    criteria: Mapping[str, JsonValue]
    dedup: Mapping[str, JsonValue] = MappingProxyType({})
    admission: Mapping[str, tuple[str, ...]] = MappingProxyType({})
    attention: str = "standard"
    exclusive: bool = False
    category: str = "auto"


@dataclass(frozen=True, slots=True)
class BatchWindow:
    """Maximum input volume accepted by one analysis request."""

    messages_per_batch: int
    max_characters: int


@dataclass(frozen=True, slots=True)
class SourceReference:
    message_id: int
    link: str | None


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    canonical_message_id: int
    duplicate_message_ids: tuple[int, ...]
    source_refs: tuple[SourceReference, ...]


@dataclass(frozen=True, slots=True)
class Finding:
    rule_id: str
    priority: str
    summary: str
    evidence: tuple[str, ...]
    source_refs: tuple[SourceReference, ...] = ()
    confidence: float = 0.0
    matched_rule_ids: tuple[str, ...] = ()
    uncertainty: tuple[str, ...] = ()
    recommended_actions: tuple[str, ...] = ()
    cves: tuple[str, ...] = ()
    cvss: tuple[str, ...] = ()
    exploitation_status: str | None = None
    affected_products: tuple[str, ...] = ()
    platforms: tuple[str, ...] = ()
    regions: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()
    malware_or_actor: tuple[str, ...] = ()
    summary_components: Mapping[str, str] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """Provider-neutral analysis result consumed by the application layer."""

    findings: tuple[Finding, ...]
    summary: str
    duplicate_groups: tuple[DuplicateGroup, ...] = ()
    processed_message_ids: tuple[int, ...] = ()
    excluded_message_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class ChunkResult:
    """Validated extraction output for one bounded source chunk."""

    chunk_index: int
    message_ids: tuple[int, ...]
    content: str
    observations: tuple[ObservationFeatures, ...] = ()


@dataclass(frozen=True, slots=True)
class ReportContext:
    """Trusted metadata used to render one audit report."""

    processed_ids: tuple[int, ...]
    excluded_ids: tuple[int, ...]
    local_time: datetime
    timezone: ZoneInfo
    rules_hash: str
    pipeline_version: str
    run_id: str
    priority_ranks: Mapping[str, int]
    telegram_max_length: int = 4_000
    read_ids: tuple[int, ...] = ()
    incident_decisions: tuple[IncidentDecision, ...] = ()
    incident_counts: IncidentCounts = IncidentCounts()
    incident_mode: str = "shadow"
    observation_decisions: Mapping[int, IncidentDecision] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class RenderedReport:
    """Rendered, transport-ready digest artifact."""

    summary: str
    markdown: str
    filename: str
    run_id: str
    counters: IncidentCounts = IncidentCounts()


@dataclass(frozen=True, slots=True)
class RunTelemetry:
    """Codex byte/attempt accounting for one analysis phase."""

    codex_invocations: int = 0
    analysis_attempts: int = 0
    prompt_bytes: int = 0
    input_bytes: int = 0
    rules_bytes: int = 0
    schema_bytes: int = 0
    bytes_out: int = 0
    gatekeeper_evaluated: int = 0
    gatekeeper_filtered: int = 0
    gatekeeper_hard_passed: int = 0
    duration_ms: int = 0


@dataclass(frozen=True, slots=True)
class RunManifest:
    """Durable audit record for a digest lifecycle."""

    run_id: str
    started_at: datetime
    completed_at: datetime | None
    rules_hash: str
    message_count: int
    status: str = "started"
    message_id_min: int | None = None
    message_id_max: int | None = None
    chunk_count: int = 0
    artifact_id: str | None = None
    delivery_state: str = "none"
    summary_message_id: int | None = None
    document_message_id: int | None = None
    error_category: str | None = None
    error_detail: str | None = None
    telemetry: RunTelemetry = RunTelemetry()


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """Result returned after a digest lifecycle reaches a terminal state."""

    status: str
    run_id: str
    report_path: Path | None = None
    checkpoint: int | None = None
    incident_counts: IncidentCounts = IncidentCounts()


@runtime_checkable
class Report(Protocol):
    """Provider-neutral report value passed between rendering and delivery."""

    summary: str
    markdown: str
    filename: str
    run_id: str
