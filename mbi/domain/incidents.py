"""Provider-neutral incident registry values."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Mapping

if TYPE_CHECKING:
    from mbi.domain.models import JsonValue

IncidentDecisionKind = Literal[
    "new_incident",
    "material_update",
    "duplicate_observation",
    "authoritative_confirmation",
    "uncertain",
    "excluded",
]


@dataclass(frozen=True, slots=True)
class ObservationFact:
    type: str
    value: str
    claim_status: str
    evidence: tuple[str, ...]
    fact_id: str | None = None
    supersedes: str | None = None
    retracts: str | None = None


@dataclass(frozen=True, slots=True)
class ObservationFeatures:
    message_id: int
    identifiers: tuple[str, ...]
    actors: tuple[str, ...]
    malware: tuple[str, ...]
    victims: tuple[str, ...]
    vendors_products: tuple[str, ...]
    event_time: datetime | None
    facts: tuple[ObservationFact, ...]
    impact: tuple[str, ...]
    exploitation: tuple[str, ...]
    source_role: str
    confidence: float
    matched_rule_ids: tuple[str, ...] = ()
    priority: str | None = None
    identity_by_rule: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    profile_data: Mapping[str, JsonValue] = field(default_factory=dict)
    summary: str = ""
    tags: tuple[str, ...] = ()
    filtered_by: str | None = None


@dataclass(frozen=True, slots=True)
class RuleIncidentDecision:
    rule_id: str
    incident_id: str | None
    kind: IncidentDecisionKind
    reason_codes: tuple[str, ...]
    observed_at: datetime
    policy_hash: str


@dataclass(frozen=True, slots=True)
class AuthorityClassification:
    source_role: str
    is_authoritative: bool
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Observation:
    message_id: int
    canonical_url: str | None
    content_hash: str
    features: ObservationFeatures
    canonical_summary: str | None = None
    published_at: datetime | None = None
    identity_shadow: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Incident:
    incident_id: str
    first_seen_at: datetime
    last_seen_at: datetime
    identity_keys: tuple[str, ...]
    current_facts: tuple[ObservationFact, ...]


@dataclass(frozen=True, slots=True)
class IncidentRevision:
    revision_id: str
    incident_id: str
    observed_at: datetime
    source_message_id: int
    material_facts: tuple[ObservationFact, ...]


@dataclass(frozen=True, slots=True)
class IncidentDecision:
    kind: IncidentDecisionKind
    incident_id: str | None
    candidate_ids: tuple[str, ...]
    reason_codes: tuple[str, ...]
    identity_confidence: float
    material_facts: tuple[ObservationFact, ...]


@dataclass(frozen=True, slots=True)
class IncidentMutationPlan:
    observation: Observation
    decision: IncidentDecision
    incident: Incident | None
    revision: IncidentRevision | None
    rule_decisions: tuple[RuleIncidentDecision, ...] = ()
    per_rule_plans: tuple["IncidentMutationPlan", ...] = ()


@dataclass(frozen=True, slots=True)
class IncidentCounts:
    input_messages: int = 0
    pre_filter_exact_duplicates: int = 0
    codex_analyzed: int = 0
    new_incidents: int = 0
    material_updates: int = 0
    authoritative_confirmations: int = 0
    duplicate_observations: int = 0
    uncertain_observations: int = 0
    excluded_observations: int = 0


@dataclass(frozen=True, slots=True)
class DeliveryOutboxItem:
    delivery_id: str
    run_id: str
    report_path: Path
    summary_payload: str
    summary_message_id: int | None = None
    document_message_id: int | None = None
    status: str = "pending"
    last_error: str | None = None


__all__ = [
    "AuthorityClassification",
    "DeliveryOutboxItem",
    "Incident",
    "IncidentCounts",
    "IncidentDecision",
    "IncidentDecisionKind",
    "IncidentMutationPlan",
    "IncidentRevision",
    "Observation",
    "ObservationFact",
    "ObservationFeatures",
    "RuleIncidentDecision",
]
