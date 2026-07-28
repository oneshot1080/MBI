"""Strict TOML configuration loading for the MTI digest."""

from __future__ import annotations

import hashlib
import json
import math
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .configuration.loader import load_settings
from .errors import ConfigError
from .models import (
    AppConfig,
    BatchConfig,
    CodexConfig,
    DeliveryConfig,
    ReportConfig,
    RuleDefinition,
    TelegramConfig,
)

_ENV_REFERENCE = re.compile(r"^\$\{([A-Z][A-Z0-9_]*)\}$")
_SECTIONS = {
    "profile",
    "telegram",
    "batch",
    "codex",
    "report",
    "delivery",
    "priorities",
    "evidence_policy",
    "validation",
    "catalogs",
    "rules",
}
_SECTION_FIELDS = {
    "profile": {"id", "timezone"},
    "telegram": {"api_id", "api_hash", "session", "source_channel", "bot_token", "destination_chat"},
    "batch": {"messages_per_batch", "max_characters"},
    "codex": {"binary", "model", "timeout_seconds", "max_attempts"},
    "report": {"retention_days"},
    "delivery": {"max_attempts", "retry_delay_seconds"},
    "validation": {"criteria_numeric_ranges"},
}
_RULE_FIELDS = {"id", "enabled", "priority", "description", "criteria"}
def load_config(path: Path, environ: Mapping[str, str]) -> AppConfig:
    """Load an MTI TOML file, resolving environment references and validating shape."""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"unable to load configuration: {error}") from error
    if raw.get("config_version") == 1:
        return _load_versioned_config(path, environ, raw)
    _reject_unknown("document", raw, _SECTIONS)
    resolved = _resolve_environment(raw, environ)

    profile = _section(resolved, "profile")
    telegram = _section(resolved, "telegram")
    batch = _section(resolved, "batch")
    codex = _section(resolved, "codex")
    report = _section(resolved, "report")
    delivery = _section(resolved, "delivery")
    priorities = _section(resolved, "priorities")
    evidence_policy = _section(resolved, "evidence_policy")
    validation = _section(resolved, "validation")
    catalogs = _section(resolved, "catalogs")
    for name, value in (
        ("profile", profile), ("telegram", telegram), ("batch", batch),
        ("codex", codex), ("report", report), ("delivery", delivery),
        ("validation", validation),
    ):
        _reject_unknown(name, value, _SECTION_FIELDS[name])
    for name, value in (("priorities", priorities), ("evidence_policy", evidence_policy), ("catalogs", catalogs)):
        if not _is_json_compatible(value):
            raise ConfigError(f"{name} must contain only JSON-compatible values")

    try:
        timezone = ZoneInfo(_string(profile, "timezone"))
    except ZoneInfoNotFoundError as error:
        raise ConfigError(f"invalid timezone: {profile.get('timezone')!r}") from error

    criteria_numeric_ranges = _criteria_numeric_ranges(validation)
    normalized_priorities = _priorities(priorities)
    rules = _rules(resolved.get("rules"), criteria_numeric_ranges, set(normalized_priorities))
    normalized_catalogs = _freeze(catalogs)
    normalized_evidence_policy = _freeze(evidence_policy)
    rules_hash = _rules_hash(
        rules, normalized_catalogs, normalized_priorities, normalized_evidence_policy
    )
    return AppConfig(
        profile_id=_string(profile, "id"), timezone=timezone,
        telegram=TelegramConfig(
            api_id=_integer(telegram, "api_id"), api_hash=_string(telegram, "api_hash"),
            session=Path(_string(telegram, "session")), source_channel=_string(telegram, "source_channel"),
            bot_token=_string(telegram, "bot_token"),
            destination_chat=_integer(telegram, "destination_chat"),
        ),
        batch=BatchConfig(_positive_integer(batch, "messages_per_batch"), _positive_integer(batch, "max_characters")),
        codex=CodexConfig(
            Path(_string(codex, "binary")), _string(codex, "model"),
            _positive_integer(codex, "timeout_seconds"), _positive_integer(codex, "max_attempts"),
        ),
        report=ReportConfig(_positive_integer(report, "retention_days")), rules=rules, rules_hash=rules_hash,
        catalogs=normalized_catalogs, priorities=normalized_priorities, evidence_policy=normalized_evidence_policy,
        delivery=DeliveryConfig(_positive_integer(delivery, "max_attempts"), _positive_number(delivery, "retry_delay_seconds")),
    )


def _load_versioned_config(
    path: Path, environ: Mapping[str, str], raw: Mapping[str, object]
) -> AppConfig:
    """Validate a versioned bundle, then adapt its legacy rule document."""
    load_settings(path)
    includes = raw.get("includes")
    if not isinstance(includes, list) or len(includes) != 1 or not isinstance(includes[0], str):
        raise ConfigError("versioned configuration must include exactly one legacy rule document")
    return load_config(path.parent / includes[0], environ)


def _section(data: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise ConfigError(f"missing or invalid [{name}] section")
    return value


def _rules(value: object, criteria_numeric_ranges: Mapping[str, tuple[float, float]], priority_names: set[str]) -> tuple[RuleDefinition, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigError("missing or invalid [[rules]] entries")
    rules: list[RuleDefinition] = []
    ids: set[str] = set()
    for index, rule in enumerate(value):
        if not isinstance(rule, dict):
            raise ConfigError(f"rule {index} must be a table")
        _reject_unknown(f"rule {index}", rule, _RULE_FIELDS)
        criteria = rule.get("criteria")
        if not isinstance(criteria, dict):
            raise ConfigError(f"rule {index} is missing criteria")
        rule_id = _string(rule, "id")
        if rule_id in ids:
            raise ConfigError(f"duplicate rule id: {rule_id}")
        ids.add(rule_id)
        if not _is_json_compatible(criteria):
            raise ConfigError(f"rule {rule_id} criteria must contain only JSON-compatible values")
        _validate_numeric_criteria(rule_id, criteria, criteria_numeric_ranges)
        priority = _string(rule, "priority")
        if priority not in priority_names:
            raise ConfigError(f"rule {rule_id} priority must be a configured priority")
        rules.append(RuleDefinition(rule_id, _boolean(rule, "enabled"), priority, _string(rule, "description"), _freeze(criteria)))
    return tuple(rules)


def _is_json_compatible(value: object) -> bool:
    if value is None or isinstance(value, (str, int, bool)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_is_json_compatible(item) for item in value)
    if isinstance(value, Mapping):
        return all(isinstance(key, str) and _is_json_compatible(item) for key, item in value.items())
    return False


def _criteria_numeric_ranges(validation: Mapping[str, Any]) -> Mapping[str, tuple[float, float]]:
    raw_ranges = validation.get("criteria_numeric_ranges")
    if not isinstance(raw_ranges, Mapping):
        raise ConfigError("validation criteria_numeric_ranges must be a table")
    ranges: dict[str, tuple[float, float]] = {}
    for name, bounds in raw_ranges.items():
        if not isinstance(name, str) or not isinstance(bounds, list) or len(bounds) != 2:
            raise ConfigError("validation criteria_numeric_ranges entries must be two-number lists")
        minimum, maximum = bounds
        if (
            any(
                not isinstance(bound, (int, float))
                or isinstance(bound, bool)
                or (isinstance(bound, float) and not math.isfinite(bound))
                for bound in bounds
            )
            or minimum > maximum
        ):
            raise ConfigError(f"validation criteria_numeric_ranges {name} must be an ordered numeric range")
        ranges[name] = (float(minimum), float(maximum))
    return MappingProxyType(ranges)


def _validate_numeric_criteria(rule_id: str, criteria: Mapping[str, Any], ranges: Mapping[str, tuple[float, float]]) -> None:
    for name, (minimum, maximum) in ranges.items():
        value = criteria.get(name)
        if value is not None and (not isinstance(value, (int, float)) or isinstance(value, bool) or not minimum <= float(value) <= maximum):
            raise ConfigError(f"rule {rule_id} {name} must be within {minimum}..{maximum}")


def _resolve_environment(value: Any, environ: Mapping[str, str]) -> Any:
    if isinstance(value, dict):
        return {key: _resolve_environment(item, environ) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve_environment(item, environ) for item in value]
    if isinstance(value, str):
        match = _ENV_REFERENCE.fullmatch(value)
        if match:
            try:
                return environ[match.group(1)]
            except KeyError as error:
                raise ConfigError(f"missing environment variable: {match.group(1)}") from error
    return value


def _rules_hash(
    rules: tuple[RuleDefinition, ...],
    catalogs: Mapping[str, object],
    priorities: Mapping[str, object],
    evidence_policy: Mapping[str, object],
) -> str:
    payload = {
        "rules": [{"id": rule.id, "priority": rule.priority, "description": rule.description, "criteria": rule.criteria} for rule in rules if rule.enabled],
        "catalogs": catalogs, "priorities": priorities, "evidence_policy": evidence_policy,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=dict)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _reject_unknown(context: str, values: Mapping[str, Any], allowed: set[str]) -> None:
    unknown = set(values).difference(allowed)
    if unknown:
        raise ConfigError(f"unsupported field in {context}: {sorted(unknown)[0]}")


def _string(values: Mapping[str, Any], name: str) -> str:
    value = values.get(name)
    if not isinstance(value, str) or not value:
        raise ConfigError(f"{name} must be a non-empty string")
    return value


def _integer(values: Mapping[str, Any], name: str) -> int:
    try:
        return int(_string(values, name))
    except ValueError as error:
        raise ConfigError(f"{name} must be an integer") from error


def _positive_integer(values: Mapping[str, Any], name: str) -> int:
    value = values.get(name)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ConfigError(f"{name} must be a positive integer")
    return value


def _positive_number(values: Mapping[str, Any], name: str) -> float:
    value = values.get(name)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{name} must be a positive number")
    return float(value)


def _priorities(value: Mapping[str, Any]) -> Mapping[str, int]:
    if not value:
        raise ConfigError("priorities must not be empty")
    result: dict[str, int] = {}
    for name, rank in value.items():
        if not isinstance(name, str) or not name or not isinstance(rank, int) or isinstance(rank, bool) or rank <= 0:
            raise ConfigError("priorities entries must use non-empty names and positive integer ranks")
        result[name] = rank
    return _freeze(result)


def _boolean(values: Mapping[str, Any], name: str) -> bool:
    value = values.get(name)
    if not isinstance(value, bool):
        raise ConfigError(f"{name} must be a boolean")
    return value
