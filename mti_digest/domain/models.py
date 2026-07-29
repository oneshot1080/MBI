"""Provider-neutral values shared by application use cases."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, Protocol, runtime_checkable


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

    summary_message_id: int | None = None
    document_message_id: int | None = None
    external_id: str | None = None


@dataclass(frozen=True, slots=True)
class AnalysisPolicy:
    """Rules projection supplied to an analyzer without provider details."""

    rules_hash: str
    rules: Mapping[str, object] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """Provider-neutral analysis result consumed by the application layer."""

    summary: str


@dataclass(frozen=True, slots=True)
class RenderedReport:
    """Rendered, transport-ready digest artifact."""

    summary: str
    markdown: str
    filename: str
    run_id: str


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


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """Result returned after a digest lifecycle reaches a terminal state."""

    status: str
    run_id: str
    report_path: Path | None = None
    checkpoint: int | None = None


@runtime_checkable
class Report(Protocol):
    """Provider-neutral report value passed between rendering and delivery."""

    summary: str
    markdown: str
    filename: str
    run_id: str
