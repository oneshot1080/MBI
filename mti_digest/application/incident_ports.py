"""Application-owned persistence protocols for the incident operational store."""

from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol, runtime_checkable

from mti_digest.domain.incidents import (
    DeliveryOutboxItem,
    Incident,
    IncidentRevision,
    Observation,
    ObservationFeatures,
)
from mti_digest.domain.models import Checkpoint, RunManifest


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
    def candidates(
        self, features: ObservationFeatures, as_of: datetime
    ) -> tuple[Incident, ...]: ...

    def get(self, incident_id: str) -> Incident | None: ...

    def create(self, incident: Incident) -> None: ...

    def add_revision(self, revision: IncidentRevision) -> None: ...

    def add_observation(self, incident_id: str | None, observation: Observation) -> None: ...


@runtime_checkable
class DeliveryOutboxRepository(Protocol):
    def get(self, delivery_id: str) -> DeliveryOutboxItem | None: ...

    def pending(self, limit: int = 50) -> tuple[DeliveryOutboxItem, ...]: ...

    def enqueue(self, item: DeliveryOutboxItem) -> None: ...

    def record_summary(self, delivery_id: str, message_id: int) -> None: ...

    def record_document(self, delivery_id: str, message_id: int) -> None: ...

    def record_error(self, delivery_id: str, detail: str, *, ambiguous: bool) -> None: ...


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
    "IncidentRepository",
    "OperationalStore",
    "OperationalUnitOfWork",
    "RunRepository",
    "TransactionCheckpointRepository",
]
