"""Immutable data models shared by MTI digest components."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping
from zoneinfo import ZoneInfo

from mti_digest.domain.models import Message
from mti_digest.domain.models import RunManifest as DomainRunManifest

# Compatibility re-exports for legacy callers. The implementations live in domain.
MessageRecord = Message
RunManifest = DomainRunManifest


@dataclass(frozen=True, slots=True)
class TelegramConfig:
    api_id: int
    api_hash: str
    session: Path
    source_channel: str
    bot_token: str
    destination_chat: int


@dataclass(frozen=True, slots=True)
class BatchConfig:
    messages_per_batch: int
    max_characters: int


@dataclass(frozen=True, slots=True)
class CodexConfig:
    binary: Path
    model: str
    timeout_seconds: int
    max_attempts: int


@dataclass(frozen=True, slots=True)
class ReportConfig:
    retention_days: int


@dataclass(frozen=True, slots=True)
class DeliveryConfig:
    max_attempts: int
    retry_delay_seconds: float


@dataclass(frozen=True, slots=True)
class RuleDefinition:
    id: str
    enabled: bool
    priority: str
    description: str
    criteria: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class AppConfig:
    profile_id: str
    timezone: ZoneInfo
    telegram: TelegramConfig
    batch: BatchConfig
    codex: CodexConfig
    report: ReportConfig
    rules: tuple[RuleDefinition, ...]
    rules_hash: str
    catalogs: Mapping[str, object] = MappingProxyType({})
    priorities: Mapping[str, int] = MappingProxyType({})
    evidence_policy: Mapping[str, object] = MappingProxyType({})
    delivery: DeliveryConfig = DeliveryConfig(3, 2.0)


@dataclass(frozen=True, slots=True)
class ChunkResult:
    chunk_index: int
    message_ids: tuple[int, ...]
    content: str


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


@dataclass(frozen=True, slots=True)
class SynthesisResult:
    findings: tuple[Finding, ...]
    summary: str
    duplicate_groups: tuple[DuplicateGroup, ...] = ()
    processed_message_ids: tuple[int, ...] = ()
    excluded_message_ids: tuple[int, ...] = ()
