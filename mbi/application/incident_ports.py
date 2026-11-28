"""Application-owned persistence protocols for the incident operational store."""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Protocol, runtime_checkable

from mbi.domain.incidents import (
    DeliveryOutboxItem,
    Incident,
    IncidentDecision,
    IncidentRevision,
    Observation,
    ObservationFeatures,
    RuleIncidentDecision,
)
from mbi.domain.models import Checkpoint, Message, RunManifest


@runtime_checkable
class TransactionCheckpointRepository(Protocol):
    def load(self) -> Checkpoint | None: ...

    def load_required(self) -> Checkpoint: ...

    def put(self, checkpoint: Checkpoint) -> None: ...


@runtime_checkable
class RunRepository(Protocol):
    def get(self, run_id: str) -> RunManifest | None: ...

    def put(self, manifest: RunManifest) -> None: ...


@runtime_checkable
class IncidentRepository(Protocol):
    def save_policy_snapshot(self, policy_hash: str, payload_json: str) -> None: ...

    def add_rule_decision(self, decision: RuleIncidentDecision, message_id: int) -> None: ...
    def candidates(
        self, features: ObservationFeatures, as_of: datetime, rule_id: str | None = None,
        *,
        identity_fields: tuple[str, ...] = (),
        identity_key_groups: tuple[tuple[str, ...], ...] = (),
    ) -> tuple[Incident, ...]: ...

    def get(self, incident_id: str) -> Incident | None: ...

    def create(self, incident: Incident) -> None: ...

    def update(self, incident: Incident) -> None: ...

    def upsert_rule_state(
        self, incident_id: str, rule_id: str, first_seen_at: datetime, last_seen_at: datetime,
        identity: Mapping[str, str] | None = None,
    ) -> None: ...

    def add_source(self, incident_id: str, observation: Observation) -> None: ...

    def add_revision(self, revision: IncidentRevision) -> None: ...

    def add_observation(
        self,
        incident_id: str | None,
        observation: Observation,
        *,
        decision: IncidentDecision | None = None,
    ) -> None: ...

    def save_raw_message(self, message: Message) -> None: ...

    def record_observation_decision(self, message_id: int, decision: IncidentDecision) -> None: ...


@runtime_checkable
class DeliveryOutboxRepository(Protocol):
    def get(self, delivery_id: str) -> DeliveryOutboxItem | None: ...

    def pending(self, limit: int = 50) -> tuple[DeliveryOutboxItem, ...]: ...

    def enqueue(self, item: DeliveryOutboxItem) -> None: ...

    def record_summary(self, delivery_id: str, message_id: int) -> None: ...

    def record_document(self, delivery_id: str, message_id: int) -> None: ...

    def record_error(self, delivery_id: str, detail: str, *, ambiguous: bool) -> None: ...

    def requeue_ambiguous(self) -> None: ...


@runtime_checkable
class OperationalUnitOfWork(Protocol):
    @property
    def checkpoints(self) -> TransactionCheckpointRepository: ...

    @property
    def runs(self) -> RunRepository: ...

    @property
    def incidents(self) -> IncidentRepository: ...

    @property
    def outbox(self) -> DeliveryOutboxRepository: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...


STATUS_DEFAULT_LIMIT = 50
STATUS_MAX_LIMIT = 200


@dataclass(frozen=True, slots=True)
class IncidentStatusEntry:
    """Bounded typed summary; never carries raw message text."""

    incident_id: str
    first_seen_at: datetime
    last_seen_at: datetime
    observation_count: int
    revision_count: int


@dataclass(frozen=True, slots=True)
class IncidentDetail:
    incident: Incident
    observation_ids: tuple[int, ...]
    revision_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ObservationExplanation:
    message_id: int
    incident_id: str | None
    decision_kind: str
    reason_codes: tuple[str, ...]
    identity_confidence: float
    candidate_ids: tuple[str, ...]
    material_fact_types: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OutboxStatusCounts:
    pending: int
    ambiguous: int


@runtime_checkable
class IncidentAuditReader(Protocol):
    """Read-only audit surface; implementations must not mutate state."""

    def list_status(self, limit: int = STATUS_DEFAULT_LIMIT) -> tuple[IncidentStatusEntry, ...]: ...

    def get_detail(self, incident_id: str) -> IncidentDetail | None: ...

    def explain_observation(self, message_id: int) -> ObservationExplanation | None: ...

    def outbox_counts(self) -> OutboxStatusCounts: ...


@runtime_checkable
class OperationalStore(Protocol):
    @property
    def checkpoints(self) -> TransactionCheckpointRepository: ...

    @property
    def incidents(self) -> IncidentRepository: ...

    @property
    def outbox(self) -> DeliveryOutboxRepository: ...

    def transaction(self) -> AbstractContextManager[OperationalUnitOfWork]: ...


__all__ = [
    "DeliveryOutboxRepository",
    "IncidentAuditReader",
    "IncidentDetail",
    "IncidentRepository",
    "IncidentStatusEntry",
    "ObservationExplanation",
    "OperationalStore",
    "OperationalUnitOfWork",
    "OutboxStatusCounts",
    "RunRepository",
    "STATUS_DEFAULT_LIMIT",
    "STATUS_MAX_LIMIT",
    "TransactionCheckpointRepository",
]
