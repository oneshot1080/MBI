"""Fail-closed loader for the single versioned production config bundle."""

from __future__ import annotations

import hashlib
import json
import tomllib
from collections.abc import Mapping
from datetime import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .models import (
    ApplicationSettings,
    ComponentSettings,
    RealtimeSettings,
    ServiceSettings,
    TriggeredSettings,
)
from .validation import SchemaValidationError, SemanticValidationError, validate_semantics


_ROOT_FIELDS = {"config_version", "includes", "service", "components"}
_SERVICE_FIELDS = {"mode", "timezone", "active_days", "trigger", "realtime"}
_TRIGGER_FIELDS = {"schedule_type", "every_minutes", "active_start", "active_end", "raw_calendar"}
_REALTIME_FIELDS = {
    "active_start",
    "active_end",
    "overnight_report_at",
    "morning_report_at",
    "dispatch_policy",
    "micro_batch_interval_minutes",
}
_COMPONENT_FIELDS = {"source", "analyzer", "publisher", "state_store"}
_DAY_NAMES = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}


def load_settings(path: Path) -> ApplicationSettings:
    """Load one root TOML config and hash its declared include bundle."""
    root = _load_toml(path)
    _reject_unknown("document", root, _ROOT_FIELDS)
    includes = _includes(path, root)
    service = _service(root)
    components = _components(root)
    bundle_hash = _bundle_hash(root, includes)
    return ApplicationSettings(
        config_version=_integer(root, "config_version", "config_version"),
        service=service,
        components=components,
        bundle_hash=bundle_hash,
    )


def _load_toml(path: Path) -> dict[str, Any]:
    try:
        payload = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise SchemaValidationError(f"document: unable to load configuration") from error
    if not isinstance(payload, dict):
        raise SchemaValidationError("document: root must be a table")
    return payload


def _includes(root_path: Path, document: Mapping[str, Any]) -> tuple[tuple[Path, dict[str, Any]], ...]:
    raw = document.get("includes", [])
    if not isinstance(raw, list) or not all(isinstance(item, str) and item for item in raw):
        raise SchemaValidationError("includes must be an array of non-empty paths")
    result: list[tuple[Path, dict[str, Any]]] = []
    seen: set[Path] = set()
    base = root_path.parent.resolve()
    for item in raw:
        candidate = (base / item).resolve()
        try:
            candidate.relative_to(base)
        except ValueError as error:
            raise SchemaValidationError("includes path must stay under the config directory") from error
        if candidate in seen:
            raise SchemaValidationError("includes must not contain duplicate paths")
        seen.add(candidate)
        result.append((candidate, _load_toml(candidate)))
    return tuple(result)


def _service(document: Mapping[str, Any]) -> ServiceSettings:
    raw = _table(document, "service", "service")
    _reject_unknown("service", raw, _SERVICE_FIELDS)
    mode = _string(raw, "mode", "service.mode")
    if mode not in {"triggered", "realtime"}:
        raise SchemaValidationError("service.mode must be triggered or realtime")
    try:
        timezone = ZoneInfo(_string(raw, "timezone", "service.timezone"))
    except ZoneInfoNotFoundError as error:
        raise SchemaValidationError("service.timezone must be a valid IANA timezone") from error
    active_days = _days(raw.get("active_days"))
    trigger = _trigger(_table(raw, "trigger", "service.trigger"))
    realtime = _realtime(_table(raw, "realtime", "service.realtime"))
    validate_semantics(trigger, realtime)
    return ServiceSettings(mode, timezone, active_days, trigger, realtime)


def _trigger(raw: Mapping[str, Any]) -> TriggeredSettings:
    _reject_unknown("service.trigger", raw, _TRIGGER_FIELDS)
    schedule_type = _string(raw, "schedule_type", "service.trigger.schedule_type")
    if schedule_type not in {"structured", "raw_calendar"}:
        raise SchemaValidationError("service.trigger.schedule_type must be structured or raw_calendar")
    every = raw.get("every_minutes")
    if every is not None and (not isinstance(every, int) or isinstance(every, bool)):
        raise SchemaValidationError("service.trigger.every_minutes must be an integer")
    raw_calendar = raw.get("raw_calendar")
    if raw_calendar is not None and not isinstance(raw_calendar, str):
        raise SchemaValidationError("service.trigger.raw_calendar must be a string")
    return TriggeredSettings(
        schedule_type,
        every,
        _optional_time(raw, "active_start", "service.trigger.active_start"),
        _optional_time(raw, "active_end", "service.trigger.active_end"),
        raw_calendar or None,
    )


def _realtime(raw: Mapping[str, Any]) -> RealtimeSettings:
    _reject_unknown("service.realtime", raw, _REALTIME_FIELDS)
    policy = _string(raw, "dispatch_policy", "service.realtime.dispatch_policy")
    if policy not in {"immediate", "micro_batch"}:
        raise SchemaValidationError("service.realtime.dispatch_policy must be immediate or micro_batch")
    return RealtimeSettings(
        _time(raw, "active_start", "service.realtime.active_start"),
        _time(raw, "active_end", "service.realtime.active_end"),
        _time(raw, "overnight_report_at", "service.realtime.overnight_report_at"),
        _time(raw, "morning_report_at", "service.realtime.morning_report_at"),
        policy,
        _integer(raw, "micro_batch_interval_minutes", "service.realtime.micro_batch_interval_minutes"),
    )


def _components(document: Mapping[str, Any]) -> ComponentSettings:
    raw = _table(document, "components", "components")
    _reject_unknown("components", raw, _COMPONENT_FIELDS)
    return ComponentSettings(
        _string(raw, "source", "components.source"),
        _string(raw, "analyzer", "components.analyzer"),
        _string(raw, "publisher", "components.publisher"),
        _string(raw, "state_store", "components.state_store"),
    )


def _bundle_hash(root: Mapping[str, Any], includes: tuple[tuple[Path, dict[str, Any]], ...]) -> str:
    payload = {
        "root": root,
        "includes": [{"path": path.name, "content": content} for path, content in includes],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _reject_unknown(path: str, values: Mapping[str, Any], allowed: set[str]) -> None:
    unknown = set(values).difference(allowed)
    if unknown:
        raise SchemaValidationError(f"{path}.{sorted(unknown)[0]} is not supported")


def _table(values: Mapping[str, Any], name: str, path: str) -> Mapping[str, Any]:
    value = values.get(name)
    if not isinstance(value, dict):
        raise SchemaValidationError(f"{path} must be a table")
    return value


def _string(values: Mapping[str, Any], name: str, path: str) -> str:
    value = values.get(name)
    if not isinstance(value, str) or not value:
        raise SchemaValidationError(f"{path} must be a non-empty string")
    return value


def _integer(values: Mapping[str, Any], name: str, path: str) -> int:
    value = values.get(name)
    if not isinstance(value, int) or isinstance(value, bool):
        raise SchemaValidationError(f"{path} must be an integer")
    return value


def _time(values: Mapping[str, Any], name: str, path: str) -> time:
    value = _string(values, name, path)
    try:
        return time.fromisoformat(value)
    except ValueError as error:
        raise SchemaValidationError(f"{path} must be HH:MM") from error


def _optional_time(values: Mapping[str, Any], name: str, path: str) -> time | None:
    return _time(values, name, path) if name in values else None


def _days(value: object) -> tuple[int, ...]:
    if not isinstance(value, list) or not value:
        raise SchemaValidationError("service.active_days must be a non-empty array")
    result: list[int] = []
    for item in value:
        if not isinstance(item, str) or item not in _DAY_NAMES:
            raise SchemaValidationError("service.active_days contains an invalid day")
        if _DAY_NAMES[item] not in result:
            result.append(_DAY_NAMES[item])
    return tuple(result)
