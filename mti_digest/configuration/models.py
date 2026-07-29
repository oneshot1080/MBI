"""Immutable typed configuration objects for one production deployment."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from pathlib import Path
from typing import Literal, Mapping
from zoneinfo import ZoneInfo

RuntimeMode = Literal["triggered", "realtime"]
ScheduleType = Literal["structured", "raw_calendar"]
DispatchPolicy = Literal["immediate", "micro_batch"]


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


@dataclass(frozen=True, slots=True)
class ProvidersConfig:
    telegram: TelegramProviderConfig
    codex: CodexProviderConfig


@dataclass(frozen=True, slots=True)
class RuleDefinition:
    id: str
    enabled: bool
    priority: str
    description: str
    criteria: Mapping[str, object]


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


@dataclass(frozen=True, slots=True)
class RetentionConfig:
    report_days: int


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
    bundle_hash: str


__all__ = [
    "CodexProviderConfig",
    "ComponentConfig",
    "DispatchPolicy",
    "ProductionConfig",
    "ProvidersConfig",
    "RealtimeSchedule",
    "PipelineConfig",
    "RetentionConfig",
    "RuleDefinition",
    "RulesConfig",
    "RuntimeConfig",
    "RuntimeMode",
    "ScheduleType",
    "ServiceConfig",
    "TelegramProviderConfig",
    "TriggerSchedule",
]
