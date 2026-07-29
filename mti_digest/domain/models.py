"""Provider-neutral values shared by application use cases."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Protocol, runtime_checkable

from mti_digest.models import MessageRecord

Message = MessageRecord


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """Monotonic source position that may be committed after delivery."""

    last_processed_message_id: int


@dataclass(frozen=True, slots=True)
class DeliveryReceipt:
    """Acknowledgement returned only after a report is delivered."""

    external_id: str


@dataclass(frozen=True, slots=True)
class AnalysisPolicy:
    """Rules projection supplied to an analyzer without provider details."""

    rules_hash: str
    rules: Mapping[str, object] = MappingProxyType({})


@runtime_checkable
class AnalysisResult(Protocol):
    """Provider-neutral analysis result consumed by the application layer."""


@runtime_checkable
class Report(Protocol):
    """Provider-neutral report value passed between rendering and delivery."""

    summary: str
    markdown: str
    filename: str
    run_id: str
