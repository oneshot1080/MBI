"""Immutable typed configuration objects for one production deployment."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Mapping
from zoneinfo import ZoneInfo

from mbi.domain.models import JsonValue
from mbi.domain.profile import ProfileMetadata

RuntimeMode = Literal["triggered", "realtime"]
ScheduleType = Literal["structured", "raw_calendar"]
DispatchPolicy = Literal["immediate", "micro_batch", "adaptive_debounce"]
IncidentMode = Literal["shadow", "enforce"]
RuleAttention = Literal["standard", "focus"]


@dataclass(frozen=True, slots=True)
class TriggerSchedule:
    schedule_type: ScheduleType
    every_minutes: int | None
    active_start: time | None
    active_end: time | None
    raw_calendar: str | None


@dataclass(frozen=True, slots=True)
class RealtimeSchedule:
    active_start: time
    active_end: time
    overnight_report_at: time
    morning_report_at: time
    dispatch_policy: DispatchPolicy
    micro_batch_interval_minutes: int
    continuous: bool = False
    micro_batch_max_messages: int = 0
    debounce_seconds: float = 20.0
    max_debounce_seconds: float = 60.0
    evening_report_at: time = time(18, 0)


@dataclass(frozen=True, slots=True)
class ServiceConfig:
    mode: RuntimeMode
    timezone: ZoneInfo
    active_days: tuple[int, ...]
    trigger: TriggerSchedule
    realtime: RealtimeSchedule


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    state_directory: Path
    work_directory: Path
    report_directory: Path


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    database: Path
    work_directory: Path
    report_directory: Path
    lock_directory: Path


@dataclass(frozen=True, slots=True)
class ComponentConfig:
    source: str
    analyzer: str
    renderer: str
    publisher: str
    state_store: str
    report_store: str


@dataclass(frozen=True, slots=True)
class PipelineConfig:
    messages_per_batch: int
    max_characters: int
    emit_batch_report: bool = True
    preprocessor: str = "none"
    dedup_window_hours: int = 48
    dedup_similarity_threshold: float = 0.62
    negative_sample_rate: float = 0.12


@dataclass(frozen=True, slots=True)
class TelegramProviderConfig:
    api_id: int
    api_hash: str
    session: Path
    source_channel: str
    bot_token: str
    destination_chat: int


@dataclass(frozen=True, slots=True)
class CodexProviderConfig:
    binary: Path
    model: str
    reasoning_effort: str | None = None


@dataclass(frozen=True, slots=True)
class AgyProviderConfig:
    binary: Path
    model: str = "gemini-3.8-flash-high"
    reasoning_effort: str | None = None


@dataclass(frozen=True, slots=True)
class ProvidersConfig:
    telegram: TelegramProviderConfig
    codex: CodexProviderConfig | None = None


@dataclass(frozen=True, slots=True)
class DedupPolicy:
    enabled: bool
    ttl_hours: int | str
    identity_fields: tuple[str, ...]
    material_fact_types: tuple[str, ...]
    authoritative_sources: tuple[str, ...]
    identity_key_groups: tuple[tuple[str, ...], ...] = ()
    secondary_ttl_hours: int | None = None

    def effective_key_groups(self) -> tuple[tuple[str, ...], ...]:
        """Return OR-of-AND identity key groups, falling back to identity_fields."""
        if self.identity_key_groups:
            return self.identity_key_groups
        if self.identity_fields:
            return (self.identity_fields,)
        return ()

    def all_identity_fields(self) -> tuple[str, ...]:
        """Return deduplicated union of identity_fields and identity_key_groups."""
        ordered = list(self.identity_fields)
        seen = set(ordered)
        for group in self.identity_key_groups:
            for field_name in group:
                if field_name not in seen:
                    seen.add(field_name)
                    ordered.append(field_name)
        return tuple(ordered)


RuleCategory = Literal["vulnerability", "campaign", "auto"]


@dataclass(frozen=True, slots=True)
class RuleDefinition:
    id: str
    enabled: bool
    priority: str
    description: str
    criteria: Mapping[str, object]
    dedup: DedupPolicy
    admission: Mapping[str, tuple[str, ...]] = MappingProxyType({})
    attention: RuleAttention = "standard"
    exclusive: bool = False
    category: RuleCategory = "auto"


@dataclass(frozen=True, slots=True)
class RulesConfig:
    rules: tuple[RuleDefinition, ...]
    catalogs: Mapping[str, object]
    priorities: Mapping[str, int]
    evidence_policy: Mapping[str, object]
    numeric_ranges: Mapping[str, tuple[float, float]]


@dataclass(frozen=True, slots=True)
class ResilienceConfig:
    codex_timeout_seconds: int
    codex_max_attempts: int
    delivery_max_attempts: int
    delivery_retry_delay_seconds: float
    catch_up_page_messages: int = 100
    analysis_max_parallel_chunks: int = 2
    max_catch_up_messages: int = 0


@dataclass(frozen=True, slots=True)
class RetentionConfig:
    report_days: int


@dataclass(frozen=True, slots=True)
class AutoReportConfig:
    enabled: bool = False
    vendor_patch_min_cves: int = 4
    malware_min_chars: int = 1200
    max_concurrency: int = 1
    ai_provider: str | None = None


@dataclass(frozen=True, slots=True)
class IncidentPolicyConfig:
    mode: IncidentMode
    identity_threshold: float
    duplicate_threshold: float
    entity_aliases: Mapping[str, str]
    summary: "IncidentSummaryConfig | None" = None
    incident_id_prefix: str = "inc"

    def __post_init__(self) -> None:
        object.__setattr__(self, "entity_aliases", MappingProxyType(dict(self.entity_aliases)))
        if self.summary is None:
            object.__setattr__(self, "summary", IncidentSummaryConfig(False, time(13, 0), "admin_console"))

    @classmethod
    def defaults(cls) -> IncidentPolicyConfig:
        return cls(
            mode="shadow",
            identity_threshold=0.95,
            duplicate_threshold=0.98,
            entity_aliases=MappingProxyType({}),
        )


@dataclass(frozen=True, slots=True)
class IncidentSummaryConfig:
    enabled: bool
    daily_at: time
    destination: Literal["admin_console"]


@dataclass(frozen=True, slots=True)
class ProductionConfig:
    config_version: int
    service: ServiceConfig
    runtime: RuntimeConfig
    components: ComponentConfig
    pipeline: PipelineConfig
    providers: ProvidersConfig
    rules: RulesConfig
    resilience: ResilienceConfig
    retention: RetentionConfig
    incidents: IncidentPolicyConfig
    bundle_hash: str


ServiceSettings = ServiceConfig
TriggerScheduleSettings = TriggerSchedule
RealtimeScheduleSettings = RealtimeSchedule
ComponentSettings = ComponentConfig
PipelineSettings = PipelineConfig
ResilienceSettings = ResilienceConfig
RetentionSettings = RetentionConfig
IncidentSettings = IncidentPolicyConfig
RuleSettings = RulesConfig


@dataclass(frozen=True, slots=True)
class ProfileConfig:
    metadata: ProfileMetadata
    service: ServiceSettings
    runtime: RuntimeSettings
    components: ComponentSettings
    providers: Mapping[str, Mapping[str, JsonValue]]
    pipeline: PipelineSettings
    resilience: ResilienceSettings
    retention: RetentionSettings
    incidents: IncidentSettings
    rules: RuleSettings
    bundle_hash: str
    auto_report: AutoReportConfig = field(default_factory=AutoReportConfig)


__all__ = [
    "AgyProviderConfig",
    "AutoReportConfig",
    "CodexProviderConfig",
    "ComponentConfig",
    "DispatchPolicy",
    "IncidentMode",
    "IncidentPolicyConfig",
    "ProductionConfig",
    "ProvidersConfig",
    "RealtimeSchedule",
    "PipelineConfig",
    "ProfileConfig",
    "RetentionConfig",
    "RuleDefinition",
    "RulesConfig",
    "RuntimeConfig",
    "RuntimeSettings",
    "RuntimeMode",
    "ScheduleType",
    "ServiceConfig",
    "TelegramProviderConfig",
    "TriggerSchedule",
]
