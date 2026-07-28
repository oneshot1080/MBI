"""Immutable settings models for the config-driven runtime."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Literal
from zoneinfo import ZoneInfo


RuntimeMode = Literal["triggered", "realtime"]
ScheduleType = Literal["structured", "raw_calendar"]
DispatchPolicyName = Literal["immediate", "micro_batch"]


@dataclass(frozen=True, slots=True)
class TriggeredSettings:
    schedule_type: ScheduleType
    every_minutes: int | None
    active_start: time | None
    active_end: time | None
    raw_calendar: str | None


@dataclass(frozen=True, slots=True)
class RealtimeSettings:
    active_start: time
    active_end: time
    overnight_report_at: time
    morning_report_at: time
    dispatch_policy: DispatchPolicyName
    micro_batch_interval_minutes: int


@dataclass(frozen=True, slots=True)
class ServiceSettings:
    mode: RuntimeMode
    timezone: ZoneInfo
    active_days: tuple[int, ...]
    trigger: TriggeredSettings
    realtime: RealtimeSettings


@dataclass(frozen=True, slots=True)
class ComponentSettings:
    source: str
    analyzer: str
    publisher: str
    state_store: str


@dataclass(frozen=True, slots=True)
class ApplicationSettings:
    """Validated identity and runtime topology of one production config bundle."""

    config_version: int
    service: ServiceSettings
    components: ComponentSettings
    bundle_hash: str
