"""Immutable data models shared by MTI digest components."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping
from zoneinfo import ZoneInfo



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
