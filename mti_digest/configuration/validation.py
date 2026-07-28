"""Validation errors and semantic checks for versioned production settings."""

from __future__ import annotations

from datetime import time

from mti_digest.errors import ConfigError

from .models import RealtimeSettings, TriggeredSettings


class SchemaValidationError(ConfigError):
    """The TOML document does not match the supported configuration shape."""


class SemanticValidationError(ConfigError):
    """The document shape is valid but its values cannot operate safely."""


def validate_semantics(trigger: TriggeredSettings, realtime: RealtimeSettings) -> None:
    if trigger.schedule_type == "structured" and trigger.raw_calendar:
        raise SemanticValidationError(
            "service.trigger.raw_calendar must be empty for structured schedules"
        )
    if trigger.schedule_type == "raw_calendar" and not trigger.raw_calendar:
        raise SemanticValidationError(
            "service.trigger.raw_calendar must be set for raw_calendar schedules"
        )
    if trigger.every_minutes is not None and trigger.every_minutes <= 0:
        raise SemanticValidationError("service.trigger.every_minutes must be positive")
    if realtime.active_end <= realtime.active_start:
        raise SemanticValidationError(
            "service.realtime.active_end must be after service.realtime.active_start"
        )
    if not (realtime.active_start <= realtime.morning_report_at <= realtime.active_end):
        raise SemanticValidationError(
            "service.realtime.morning_report_at must fall inside the realtime window"
        )
    if realtime.micro_batch_interval_minutes <= 0:
        raise SemanticValidationError(
            "service.realtime.micro_batch_interval_minutes must be positive"
        )
    window_minutes = _minutes_between(realtime.active_start, realtime.active_end)
    if realtime.micro_batch_interval_minutes >= window_minutes:
        raise SemanticValidationError(
            "service.realtime.micro_batch_interval_minutes must fit inside the realtime window"
        )


def _minutes_between(start: time, end: time) -> int:
    return (end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)
