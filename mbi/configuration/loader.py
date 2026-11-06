"""Single-pass, fail-closed loader for the production configuration bundle."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tomllib
from collections.abc import Mapping
from datetime import time
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mbi.application.summary_contract import SummaryContract
from mbi.configuration.discovery import discover_profiles, load_profile
from mbi.errors import ValidationError

from .models import (
    CodexProviderConfig,
    ComponentConfig,
    DedupPolicy,
    DispatchPolicy,
    IncidentMode,
    IncidentPolicyConfig,
    IncidentSummaryConfig,
    PipelineConfig,
    ProductionConfig,
    ProfileConfig,
    ProvidersConfig,
    RealtimeSchedule,
    ResilienceConfig,
    RetentionConfig,
    RuleDefinition,
    RulesConfig,
    RuntimeConfig,
    RuntimeMode,
    RuntimeSettings,
    ScheduleType,
    ServiceConfig,
    TelegramProviderConfig,
    TriggerSchedule,
)
from .validation import ConfigSchemaError, ConfigValueError

_ENV = re.compile(r"^\$\{([A-Z][A-Z0-9_]*)\}$")
_RESPONSIBILITIES = {
    "service",
    "runtime",
    "components",
    "pipeline",
    "providers",
    "rules",
    "resilience",
    "retention",
    "incidents",
}
_ENV_ALLOWLIST: dict[str, tuple[str, ...]] = {
    "providers.telegram.api_id": ("MTI_API_ID",),
    "providers.telegram.api_hash": ("MTI_API_HASH",),
    "providers.telegram.session": ("MTI_SOURCE_SESSION", "SNI_SOURCE_SESSION"),
    "providers.telegram.source_channel": ("MTI_SOURCE_CHANNEL", "SNI_SOURCE_CHANNEL"),
    "providers.telegram.bot_token": ("MTI_BOT_TOKEN",),
    "providers.telegram.destination_chat": ("MTI_DESTINATION_CHAT", "SNI_DESTINATION_CHAT"),
    "providers.codex.binary": ("MTI_CODEX_BIN",),
    "providers.opencode.binary": ("MTI_OPENCODE_BIN",),
    "providers.commandcode.api_key": ("COMMANDCODE_API_KEY", "CMD_API_KEY"),
}
_DAYS = {
    name: index
    for index, name in enumerate(
        ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    )
}

_PROFILE_FILES = (
    "service",
    "runtime",
    "components",
    "providers",
    "pipeline",
    "resilience",
    "retention",
    "incidents",
    "rules",
)


def load_profile_config(
    profile_directory: Path, environ: Mapping[str, str] | None = None
) -> ProfileConfig:
    """Load one complete profile without consulting parent defaults."""
    environment = os.environ if environ is None else environ
    metadata = load_profile(profile_directory.parent, profile_directory.name)
    _validate_profile_summary_contract(profile_directory)
    documents: dict[str, Mapping[str, Any]] = {}
    hash_input: list[tuple[str, Mapping[str, Any]]] = []
    for responsibility in _PROFILE_FILES:
        filename = f"{responsibility}.toml"
        document = _document(profile_directory / filename)
        _unknown(filename, document, {responsibility})
        documents[responsibility] = _table(document, responsibility)
        hash_input.append((filename, document))

    providers = _resolve_provider_values(documents["providers"], environment, "providers")
    return ProfileConfig(
        metadata=metadata,
        service=_service(documents["service"]),
        runtime=_profile_runtime(documents["runtime"]),
        components=_components(documents["components"]),
        providers=cast(Mapping[str, Mapping[str, Any]], _freeze(providers)),
        pipeline=_pipeline(documents["pipeline"]),
        resilience=_resilience(documents["resilience"]),
        retention=_retention(documents["retention"]),
        incidents=_incidents(documents["incidents"]),
        rules=_rules_config(documents["rules"]),
        bundle_hash=_hash({"profile": metadata.id}, hash_input),
    )


def _validate_profile_summary_contract(profile_directory: Path) -> None:
    path = profile_directory / "schemas" / "synthesis.schema.json"
    if not path.exists():
        return
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ConfigValueError("schemas.synthesis: unable to load") from error
    if "x-mbi-summary" not in schema:
        return
    try:
        SummaryContract.from_schema(path)
    except ValidationError as error:
        raise ConfigValueError(f"schemas.synthesis: {error}") from error


def load_platform_inventory(
    profiles_root: Path, environ: Mapping[str, str] | None = None
) -> tuple[ProfileConfig, ...]:
    """Load enabled profiles and reject shared mutable runtime paths."""
    configs = tuple(
        load_profile_config(profiles_root / profile.id, environ)
        for profile in discover_profiles(profiles_root)
        if profile.enabled
    )
    _validate_runtime_path_uniqueness(configs)
    return configs


def _validate_runtime_path_uniqueness(configs: tuple[ProfileConfig, ...]) -> None:
    for attribute in ("database", "work_directory", "report_directory", "lock_directory"):
        owners: dict[Path, str] = {}
        for config in configs:
            path = getattr(config.runtime, attribute).resolve()
            if path in owners:
                label = "database path" if attribute == "database" else attribute.replace("_", " ")
                raise ConfigValueError(
                    f"{label} is shared by profiles {owners[path]} and {config.metadata.id}"
                )
            owners[path] = config.metadata.id


def _resolve_provider_values(value: Any, environment: Mapping[str, str], path: str) -> Any:
    if isinstance(value, dict):
        return {
            key: _resolve_provider_values(item, environment, f"{path}.{key}")
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _resolve_provider_values(item, environment, f"{path}[{index}]")
            for index, item in enumerate(value)
        ]
    if isinstance(value, str) and (match := _ENV.fullmatch(value)):
        try:
            return environment[match.group(1)]
        except KeyError as error:
            raise ConfigValueError(
                f"{path}: missing environment variable {match.group(1)}"
            ) from error
    return value


def load_production_config(
    path: Path, environ: Mapping[str, str] | None = None
) -> ProductionConfig:
    """Parse and validate every responsibility include into one immutable object."""
    environment = os.environ if environ is None else environ
    root = _document(path)
    _unknown("document", root, {"config_version", "includes"})
    if root.get("config_version") != 2:
        raise ConfigSchemaError("config_version must be 2")
    includes = root.get("includes")
    if not isinstance(includes, list) or not includes:
        raise ConfigSchemaError("includes must be a non-empty array")
    merged: dict[str, Any] = {}
    raw_bundle: list[tuple[str, Mapping[str, Any]]] = []
    base = path.parent.resolve()
    config_root = base
    curr = base
    while curr != curr.parent:
        if (
            (curr / "schema.json").is_file()
            or (curr / "platform.toml").is_file()
            or (curr / "profiles").is_dir()
        ):
            config_root = curr
            break
        curr = curr.parent

    for index, include in enumerate(includes):
        if not isinstance(include, str) or not include:
            raise ConfigSchemaError(f"includes[{index}] must be a non-empty path")
        included_path = (base / include).resolve()
        try:
            included_path.relative_to(config_root)
        except ValueError:
            try:
                included_path.relative_to(base)
            except ValueError as error:
                raise ConfigSchemaError(
                    f"includes[{index}] must stay under config directory"
                ) from error

        document = _document(included_path)
        _unknown(f"includes[{index}]", document, _RESPONSIBILITIES)
        if len(document) != 1:
            raise ConfigSchemaError(
                f"includes[{index}] must contain exactly one responsibility table"
            )
        responsibility = next(iter(document))
        if responsibility in merged:
            raise ConfigSchemaError(f"duplicate responsibility: {responsibility}")
        merged[responsibility] = document[responsibility]
        raw_bundle.append((include, document))
    resolved = _resolve(merged, environment)
    config = ProductionConfig(
        config_version=2,
        service=_service(_table(resolved, "service")),
        runtime=_runtime(_table(resolved, "runtime")),
        components=_components(_table(resolved, "components")),
        pipeline=_pipeline(_table(resolved, "pipeline")),
        providers=_providers(_table(resolved, "providers")),
        rules=_rules_config(_table(resolved, "rules")),
        resilience=_resilience(_table(resolved, "resilience")),
        retention=_retention(_table(resolved, "retention")),
        incidents=_incidents(_table(resolved, "incidents")),
        bundle_hash=_hash(root, raw_bundle),
    )
    return config


def _document(path: Path) -> dict[str, Any]:
    try:
        value = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigSchemaError("document: unable to load configuration") from error
    if not isinstance(value, dict):
        raise ConfigSchemaError("document must be a table")
    return value


def _resolve(value: Any, environment: Mapping[str, str], path: str = "") -> Any:
    if isinstance(value, dict):
        return {
            key: _resolve(item, environment, f"{path}.{key}" if path else key)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_resolve(item, environment, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, str):
        match = _ENV.fullmatch(value)
        if not match:
            return value
        if path not in _ENV_ALLOWLIST or match.group(1) not in _ENV_ALLOWLIST[path]:
            raise ConfigValueError(f"{path} interpolation is not allowlisted")
        try:
            return environment[match.group(1)]
        except KeyError as error:
            raise ConfigValueError(
                f"{path}: missing environment variable {match.group(1)}"
            ) from error
    return value


def _service(raw: Mapping[str, Any]) -> ServiceConfig:
    _unknown("service", raw, {"mode", "timezone", "active_days", "trigger", "realtime"})
    mode = _string(raw, "mode", "service.mode")
    if mode not in {"triggered", "realtime"}:
        raise ConfigValueError("service.mode must be triggered or realtime")
    try:
        timezone = ZoneInfo(_string(raw, "timezone", "service.timezone"))
    except ZoneInfoNotFoundError as error:
        raise ConfigValueError("service.timezone must be a valid IANA timezone") from error
    active_days = raw.get("active_days")
    if not isinstance(active_days, list) or not active_days:
        raise ConfigValueError("service.active_days must be a non-empty array")
    days = tuple(
        _DAYS[_string({"day": day}, "day", f"service.active_days[{i}]")]
        for i, day in enumerate(active_days)
        if isinstance(day, str) and day in _DAYS
    )
    if len(days) != len(active_days):
        raise ConfigValueError("service.active_days contains an invalid day")
    if len(set(days)) != len(days):
        raise ConfigValueError("service.active_days must not contain duplicates")
    trigger = _trigger(_table(raw, "trigger"))
    realtime = _realtime(_table(raw, "realtime"))
    _validate_schedule(trigger, realtime)
    return ServiceConfig(cast(RuntimeMode, mode), timezone, days, trigger, realtime)


def _trigger(raw: Mapping[str, Any]) -> TriggerSchedule:
    _unknown(
        "service.trigger",
        raw,
        {"schedule_type", "every_minutes", "active_start", "active_end", "raw_calendar"},
    )
    schedule = _string(raw, "schedule_type", "service.trigger.schedule_type")
    if schedule not in {"structured", "raw_calendar"}:
        raise ConfigValueError("service.trigger.schedule_type must be structured or raw_calendar")
    every = raw.get("every_minutes")
    if every is not None and (not isinstance(every, int) or isinstance(every, bool)):
        raise ConfigValueError("service.trigger.every_minutes must be an integer")
    start = _optional_time(raw, "active_start", "service.trigger.active_start")
    end = _optional_time(raw, "active_end", "service.trigger.active_end")
    calendar = _optional_string(raw, "raw_calendar", "service.trigger.raw_calendar")
    if schedule == "structured" and (every is None or start is None or end is None):
        raise ConfigValueError(
            "service.trigger structured schedules require every_minutes, active_start and active_end"
        )
    return TriggerSchedule(cast(ScheduleType, schedule), every, start, end, calendar)


def _realtime(raw: Mapping[str, Any]) -> RealtimeSchedule:
    _unknown(
        "service.realtime",
        raw,
        {
            "active_start",
            "active_end",
            "continuous",
            "overnight_report_at",
            "morning_report_at",
            "dispatch_policy",
            "micro_batch_interval_minutes",
            "micro_batch_max_messages",
            "debounce_seconds",
            "max_debounce_seconds",
        },
    )
    policy = _string(raw, "dispatch_policy", "service.realtime.dispatch_policy")
    if policy not in {"immediate", "micro_batch", "adaptive_debounce"}:
        raise ConfigValueError("service.realtime.dispatch_policy must be immediate, micro_batch, or adaptive_debounce")
    return RealtimeSchedule(
        _time(raw, "active_start", "service.realtime.active_start"),
        _time(raw, "active_end", "service.realtime.active_end"),
        _time(raw, "overnight_report_at", "service.realtime.overnight_report_at"),
        _time(raw, "morning_report_at", "service.realtime.morning_report_at"),
        cast(DispatchPolicy, policy),
        _positive_int(
            raw, "micro_batch_interval_minutes", "service.realtime.micro_batch_interval_minutes"
        ),
        _bool(raw, "continuous", "service.realtime.continuous") if "continuous" in raw else False,
        (
            _positive_int(
                raw, "micro_batch_max_messages", "service.realtime.micro_batch_max_messages"
            )
            if "micro_batch_max_messages" in raw
            else 0
        ),
        float(raw.get("debounce_seconds", 20.0)),
        float(raw.get("max_debounce_seconds", 60.0)),
    )


def _validate_schedule(trigger: TriggerSchedule, realtime: RealtimeSchedule) -> None:
    if trigger.schedule_type == "structured" and trigger.raw_calendar:
        raise ConfigValueError(
            "service.trigger.raw_calendar must be empty for structured schedules"
        )
    if trigger.schedule_type == "raw_calendar" and not trigger.raw_calendar:
        raise ConfigValueError(
            "service.trigger.raw_calendar must be set for raw_calendar schedules"
        )
    if trigger.every_minutes is not None and trigger.every_minutes <= 0:
        raise ConfigValueError("service.trigger.every_minutes must be positive")
    if (
        trigger.active_start is not None
        and trigger.active_end is not None
        and trigger.active_end <= trigger.active_start
    ):
        raise ConfigValueError(
            "service.trigger.active_end must be after service.trigger.active_start"
        )
    if not realtime.continuous and realtime.active_end <= realtime.active_start:
        raise ConfigValueError(
            "service.realtime.active_end must be after service.realtime.active_start"
        )
    if not realtime.continuous and realtime.overnight_report_at >= realtime.morning_report_at:
        raise ConfigValueError(
            "service.realtime.overnight_report_at must be before service.realtime.morning_report_at"
        )
    if not realtime.continuous and realtime.morning_report_at > realtime.active_start:
        raise ConfigValueError(
            "service.realtime.morning_report_at must not be after service.realtime.active_start"
        )
    if not realtime.continuous and realtime.micro_batch_interval_minutes >= (
        realtime.active_end.hour * 60 + realtime.active_end.minute
    ) - (realtime.active_start.hour * 60 + realtime.active_start.minute):
        raise ConfigValueError(
            "service.realtime.micro_batch_interval_minutes must fit inside realtime window"
        )


def _runtime(raw: Mapping[str, Any]) -> RuntimeConfig:
    _unknown("runtime", raw, {"state_directory", "work_directory", "report_directory"})
    return RuntimeConfig(
        Path(_string(raw, "state_directory", "runtime.state_directory")),
        Path(_string(raw, "work_directory", "runtime.work_directory")),
        Path(_string(raw, "report_directory", "runtime.report_directory")),
    )


def _profile_runtime(raw: Mapping[str, Any]) -> RuntimeSettings:
    _unknown("runtime", raw, {"database", "work_directory", "report_directory", "lock_directory"})
    return RuntimeSettings(
        Path(_string(raw, "database", "runtime.database")),
        Path(_string(raw, "work_directory", "runtime.work_directory")),
        Path(_string(raw, "report_directory", "runtime.report_directory")),
        Path(_string(raw, "lock_directory", "runtime.lock_directory")),
    )


SUPPORTED_COMPONENTS: dict[str, set[str]] = {
    "source": {"telegram"},
    "analyzer": {"api", "codex", "opencode", "agy", "commandcode", "fallback", "composite"},
    "renderer": {"markdown"},
    "publisher": {"telegram"},
    "state_store": {"filesystem", "sqlite"},
    "report_store": {"filesystem"},
}

SUPPORTED_PROVIDERS: set[str] = {
    "api", "telegram", "codex", "agy", "opencode", "commandcode", "fallback", "composite"
}


def register_supported_component(kind: str, name: str) -> None:
    """Allow plug-and-play extension components to be recognized as valid config values."""
    if kind not in SUPPORTED_COMPONENTS:
        SUPPORTED_COMPONENTS[kind] = set()
    SUPPORTED_COMPONENTS[kind].add(name.lower())


def register_supported_provider(name: str) -> None:
    """Allow plug-and-play provider tables to be recognized in providers.toml."""
    SUPPORTED_PROVIDERS.add(name.lower())


def _components(raw: Mapping[str, Any]) -> ComponentConfig:
    _unknown(
        "components",
        raw,
        {"source", "analyzer", "renderer", "publisher", "state_store", "report_store"},
    )
    values = {
        name: _string(raw, name, f"components.{name}")
        for name in ("source", "analyzer", "renderer", "publisher", "state_store", "report_store")
    }
    for name, value in values.items():
        if name in SUPPORTED_COMPONENTS and value not in SUPPORTED_COMPONENTS[name]:
            raise ConfigValueError(f"components.{name} has unsupported component {value!r}")
    return ComponentConfig(**values)


def _pipeline(raw: Mapping[str, Any]) -> PipelineConfig:
    _unknown("pipeline", raw, {"messages_per_batch", "max_characters", "emit_batch_report"})
    return PipelineConfig(
        _positive_int(raw, "messages_per_batch", "pipeline.messages_per_batch"),
        _positive_int(raw, "max_characters", "pipeline.max_characters"),
        _bool(raw, "emit_batch_report", "pipeline.emit_batch_report") if "emit_batch_report" in raw else True,
    )


def _providers(raw: Mapping[str, Any]) -> ProvidersConfig:
    _unknown("providers", raw, SUPPORTED_PROVIDERS)
    telegram = _table(raw, "telegram", "providers.telegram")
    _unknown(
        "providers.telegram",
        telegram,
        {"api_id", "api_hash", "session", "source_channel", "bot_token", "destination_chat"},
    )
    if "codex" in raw:
        codex = _table(raw, "codex", "providers.codex")
        _unknown("providers.codex", codex, {"binary", "model", "reasoning_effort"})
        codex_config = CodexProviderConfig(
            Path(_string(codex, "binary", "providers.codex.binary")),
            _string(codex, "model", "providers.codex.model"),
            _optional_string(codex, "reasoning_effort", "providers.codex.reasoning_effort"),
        )
    else:
        codex_config = CodexProviderConfig(
            Path("codex"),
            "default",
            None,
        )
    if "agy" in raw:
        agy = _table(raw, "agy", "providers.agy")
        _unknown("providers.agy", agy, {"binary", "model", "reasoning_effort"})
    if "opencode" in raw:
        opencode = _table(raw, "opencode", "providers.opencode")
        _unknown("providers.opencode", opencode, {"binary", "model"})
    if "commandcode" in raw:
        commandcode = _table(raw, "commandcode", "providers.commandcode")
        _unknown(
            "providers.commandcode",
            commandcode,
            {"models_file", "base_url", "api_key", "timeout_seconds", "cooldown_seconds"},
        )
    if "fallback" in raw:
        fallback = _table(raw, "fallback", "providers.fallback")
        _unknown("providers.fallback", fallback, {"chain", "strategy"})
    if "composite" in raw:
        composite = _table(raw, "composite", "providers.composite")
        _unknown("providers.composite", composite, {"chain", "strategy"})
    return ProvidersConfig(
        TelegramProviderConfig(
            _positive_int(telegram, "api_id", "providers.telegram.api_id"),
            _string(telegram, "api_hash", "providers.telegram.api_hash"),
            Path(_string(telegram, "session", "providers.telegram.session")),
            _string(telegram, "source_channel", "providers.telegram.source_channel"),
            _string(telegram, "bot_token", "providers.telegram.bot_token"),
            _integer(telegram, "destination_chat", "providers.telegram.destination_chat"),
        ),
        codex_config,
    )


def _rules_config(raw: Mapping[str, Any]) -> RulesConfig:
    _unknown(
        "rules", raw, {"priorities", "evidence_policy", "catalogs", "numeric_ranges", "entries"}
    )
    priorities = raw.get("priorities")
    if not isinstance(priorities, dict) or not priorities:
        raise ConfigValueError("rules.priorities must be a non-empty table")
    priority_values = {
        name: _positive_int({"value": value}, "value", f"rules.priorities.{name}")
        for name, value in priorities.items()
    }
    entries = raw.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ConfigValueError("rules.entries must be a non-empty array")
    result = []
    seen: set[str] = set()
    for index, item in enumerate(entries):
        path = f"rules.[{index}]"
        if not isinstance(item, dict):
            raise ConfigValueError(f"{path} must be a table")
        _unknown(
            path,
            item,
            {"id", "enabled", "priority", "description", "criteria", "dedup", "admission", "attention", "exclusive"},
        )
        rule_id = _string(item, "id", f"{path}.id")
        if rule_id in seen:
            raise ConfigValueError(f"{path}.id duplicate rule id {rule_id!r}")
        seen.add(rule_id)
        priority = _string(item, "priority", f"{path}.priority")
        if priority not in priority_values:
            raise ConfigValueError(f"{path}.priority must reference rules.priorities")
        criteria = item.get("criteria", {})
        if not isinstance(criteria, dict):
            raise ConfigValueError(f"{path}.criteria must be a table")
        if not _json_compatible(criteria):
            raise ConfigValueError(f"{path}.criteria must contain JSON-compatible values")
        dedup = _dedup(item.get("dedup", {}), f"{path}.dedup")
        admission = _admission(item.get("admission", {}), f"{path}.admission")
        attention = item.get("attention", "standard")
        if attention not in {"standard", "focus"}:
            raise ConfigValueError(f"{path}.attention must be standard or focus")
        exclusive = item.get("exclusive", False)
        if not isinstance(exclusive, bool):
            raise ConfigValueError(f"{path}.exclusive must be boolean")
        if exclusive and attention != "focus":
            raise ConfigValueError(f"{path}.exclusive requires focus attention")
        result.append(
            RuleDefinition(
                rule_id,
                _bool(item, "enabled", f"{path}.enabled"),
                priority,
                _string(item, "description", f"{path}.description"),
                _freeze(criteria),
                dedup,
                admission,
                cast(Any, attention),
                exclusive,
            )
        )
    catalogs = raw.get("catalogs", {})
    evidence = raw.get("evidence_policy", {})
    ranges = raw.get("numeric_ranges", {})
    if not isinstance(catalogs, dict) or not _json_compatible(catalogs):
        raise ConfigValueError("rules.catalogs must contain JSON-compatible values")
    if not isinstance(evidence, dict) or not _json_compatible(evidence):
        raise ConfigValueError("rules.evidence_policy must contain JSON-compatible values")
    if not isinstance(ranges, dict):
        raise ConfigValueError("rules.numeric_ranges must be a table")
    numeric = {}
    for name, bounds in ranges.items():
        if (
            not isinstance(bounds, list)
            or len(bounds) != 2
            or any(
                not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v)
                for v in bounds
            )
            or bounds[0] > bounds[1]
        ):
            raise ConfigValueError(f"rules.numeric_ranges.{name} must be an ordered numeric range")
        numeric[name] = (float(bounds[0]), float(bounds[1]))
    return RulesConfig(
        tuple(result),
        _freeze(catalogs),
        _freeze(priority_values),
        _freeze(evidence),
        _freeze(numeric),
    )


def _resilience(raw: Mapping[str, Any]) -> ResilienceConfig:
    _unknown(
        "resilience",
        raw,
        {
            "codex_timeout_seconds",
            "codex_max_attempts",
            "delivery_max_attempts",
            "delivery_retry_delay_seconds",
            "catch_up_page_messages",
            "analysis_max_parallel_chunks",
            "max_catch_up_messages",
        },
    )
    return ResilienceConfig(
        codex_timeout_seconds=_positive_int(
            raw, "codex_timeout_seconds", "resilience.codex_timeout_seconds"
        ),
        codex_max_attempts=_positive_int(
            raw, "codex_max_attempts", "resilience.codex_max_attempts"
        ),
        delivery_max_attempts=_positive_int(
            raw, "delivery_max_attempts", "resilience.delivery_max_attempts"
        ),
        delivery_retry_delay_seconds=_positive_float(
            raw, "delivery_retry_delay_seconds", "resilience.delivery_retry_delay_seconds"
        ),
        catch_up_page_messages=(
            _positive_int(
                raw, "catch_up_page_messages", "resilience.catch_up_page_messages"
            )
            if "catch_up_page_messages" in raw
            else 100
        ),
        analysis_max_parallel_chunks=(
            _positive_int(
                raw, "analysis_max_parallel_chunks", "resilience.analysis_max_parallel_chunks"
            )
            if "analysis_max_parallel_chunks" in raw
            else 2
        ),
        max_catch_up_messages=(
            _positive_int(
                raw, "max_catch_up_messages", "resilience.max_catch_up_messages"
            )
            if "max_catch_up_messages" in raw
            else 0
        ),
    )


def _retention(raw: Mapping[str, Any]) -> RetentionConfig:
    _unknown("retention", raw, {"report_days"})
    return RetentionConfig(_positive_int(raw, "report_days", "retention.report_days"))


def _incidents(raw: Mapping[str, Any]) -> IncidentPolicyConfig:
    _unknown(
        "incidents",
        raw,
        {
            "mode",
            "identity_threshold",
            "duplicate_threshold",
            "entity_aliases",
            "summary",
        },
    )
    mode = _string(raw, "mode", "incidents.mode")
    if mode not in {"shadow", "enforce"}:
        raise ConfigValueError("incidents.mode must be shadow or enforce")
    aliases = _table(raw, "entity_aliases", "incidents.entity_aliases")
    entity_aliases: dict[str, str] = {}
    for alias, target in aliases.items():
        if not isinstance(alias, str) or not isinstance(target, str):
            raise ConfigValueError(
                "incidents.entity_aliases must map non-empty strings to non-empty strings"
            )
        canonical_alias = _canonical_alias(alias)
        canonical_target = _canonical_alias(target)
        if not canonical_alias or not canonical_target:
            raise ConfigValueError(
                "incidents.entity_aliases must map non-empty strings to non-empty strings"
            )
        if canonical_alias in entity_aliases:
            raise ConfigValueError(
                f"incidents.entity_aliases.{alias} is a duplicate normalized key"
            )
        entity_aliases[canonical_alias] = canonical_target
    _validate_aliases(entity_aliases)
    summary_raw = raw.get("summary", {"enabled": False, "daily_at": "13:00", "destination": "admin_console"})
    if not isinstance(summary_raw, dict):
        raise ConfigValueError("incidents.summary must be a table")
    _unknown("incidents.summary", summary_raw, {"enabled", "daily_at", "destination"})
    enabled = summary_raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigValueError("incidents.summary.enabled must be boolean")
    destination = summary_raw.get("destination", "admin_console")
    if destination != "admin_console":
        raise ConfigValueError("incidents.summary.destination must be admin_console")
    return IncidentPolicyConfig(
        mode=cast(IncidentMode, mode),
        identity_threshold=_threshold(raw, "identity_threshold", "incidents.identity_threshold"),
        duplicate_threshold=_threshold(raw, "duplicate_threshold", "incidents.duplicate_threshold"),
        entity_aliases=entity_aliases,
        summary=IncidentSummaryConfig(enabled, _time(summary_raw, "daily_at", "incidents.summary.daily_at"), destination),
    )


def _dedup(raw: Any, path: str) -> DedupPolicy:
    if not isinstance(raw, dict):
        raise ConfigValueError(f"{path} must be a table")
    _unknown(path, raw, {"enabled", "ttl_hours", "identity_fields", "material_fact_types", "authoritative_sources"})
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigValueError(f"{path}.enabled must be boolean")
    ttl = raw.get("ttl_hours", "unlimited")
    if isinstance(ttl, bool) or not (ttl == "unlimited" or (isinstance(ttl, int) and ttl > 0)):
        raise ConfigValueError(f"{path}.ttl_hours must be a positive integer or 'unlimited'")
    identity_raw = raw.get("identity_fields", [])
    if not isinstance(identity_raw, list) or not all(isinstance(item, str) and item.strip() for item in identity_raw):
        raise ConfigValueError(f"{path}.identity_fields must be a string array")
    identity = tuple(identity_raw)
    if len(identity) != len(set(identity)):
        raise ConfigValueError(f"{path}.identity_fields must not contain duplicates")
    def _optional_strings(name: str) -> tuple[str, ...]:
        values = raw.get(name, [])
        if not isinstance(values, list) or not all(isinstance(item, str) and item.strip() for item in values):
            raise ConfigValueError(f"{path}.{name} must be a string array")
        if len(values) != len(set(values)):
            raise ConfigValueError(f"{path}.{name} must not contain duplicates")
        return tuple(values)
    facts = _optional_strings("material_fact_types")
    authorities = _optional_strings("authoritative_sources")
    if enabled and not identity:
        raise ConfigValueError(f"{path}.identity_fields must be non-empty when dedup is enabled")
    return DedupPolicy(enabled, ttl, identity, facts, authorities)


def _admission(raw: Any, path: str) -> Mapping[str, tuple[str, ...]]:
    if not isinstance(raw, dict):
        raise ConfigValueError(f"{path} must be a table")
    values: dict[str, tuple[str, ...]] = {}
    for key, allowed in raw.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(allowed, list) or not allowed:
            raise ConfigValueError(f"{path} must map keys to non-empty string arrays")
        if any(not isinstance(item, str) or not item.strip() for item in allowed):
            raise ConfigValueError(f"{path}.{key} must be a non-empty string array")
        values[key] = tuple(allowed)
    return _freeze(values)


def _unique_strings(raw: Mapping[str, Any], name: str, path: str) -> tuple[str, ...]:
    values = raw.get(name)
    if not isinstance(values, list) or not values:
        raise ConfigValueError(f"{path} must be a non-empty string array")
    if any(not isinstance(value, str) or not value for value in values):
        raise ConfigValueError(f"{path} must be a non-empty string array")
    if len(set(values)) != len(values):
        raise ConfigValueError(f"{path} must not contain duplicates")
    return tuple(values)


def _validate_aliases(aliases: Mapping[str, str]) -> None:
    for start in aliases:
        seen: set[str] = set()
        current = start
        while current in aliases:
            if current in seen:
                raise ConfigValueError("incidents.entity_aliases must not contain cycles")
            seen.add(current)
            current = aliases[current]


def _canonical_alias(value: str) -> str:
    return value.strip().casefold()


def _threshold(raw: Mapping[str, Any], name: str, path: str) -> float:
    value = raw.get(name)
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or (isinstance(value, float) and not math.isfinite(value))
        or not 0 <= value <= 1
    ):
        raise ConfigValueError(f"{path} must be a number between 0 and 1")
    return float(value)


def _strict_positive_int(raw: Mapping[str, Any], name: str, path: str) -> int:
    value = raw.get(name)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ConfigValueError(f"{path} must be an integer")
    if value < 1:
        raise ConfigValueError(f"{path} must be positive")
    return value


def _table(raw: Mapping[str, Any], name: str, path: str | None = None) -> Mapping[str, Any]:
    value = raw.get(name)
    if not isinstance(value, dict):
        raise ConfigSchemaError(f"{path or name} must be a table")
    return value


def _unknown(path: str, raw: Mapping[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ConfigSchemaError(f"{path}.{unknown[0]} is not supported")


def _string(raw: Mapping[str, Any], name: str, path: str) -> str:
    value = raw.get(name)
    if not isinstance(value, str) or not value:
        raise ConfigValueError(f"{path} must be a non-empty string")
    return value


def _optional_string(raw: Mapping[str, Any], name: str, path: str) -> str | None:
    return None if name not in raw else _string(raw, name, path)


def _integer(raw: Mapping[str, Any], name: str, path: str) -> int:
    value = raw.get(name)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError as error:
            raise ConfigValueError(f"{path} must be an integer") from error
    raise ConfigValueError(f"{path} must be an integer")


def _positive_int(raw: Mapping[str, Any], name: str, path: str) -> int:
    value = _integer(raw, name, path)
    if value <= 0:
        raise ConfigValueError(f"{path} must be positive")
    return value


def _positive_float(raw: Mapping[str, Any], name: str, path: str) -> float:
    value = raw.get(name)
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ConfigValueError(f"{path} must be a positive number")
    return float(value)


def _time(raw: Mapping[str, Any], name: str, path: str) -> time:
    value = _string(raw, name, path)
    try:
        return time.fromisoformat(value)
    except ValueError as error:
        raise ConfigValueError(f"{path} must be HH:MM") from error


def _optional_time(raw: Mapping[str, Any], name: str, path: str) -> time | None:
    return None if name not in raw else _time(raw, name, path)


def _bool(raw: Mapping[str, Any], name: str, path: str) -> bool:
    value = raw.get(name)
    if not isinstance(value, bool):
        raise ConfigValueError(f"{path} must be a boolean")
    return value


def _json_compatible(value: object) -> bool:
    if value is None or isinstance(value, (str, int, bool)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_json_compatible(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _json_compatible(item) for key, item in value.items())
    return False


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _hash(root: Mapping[str, Any], includes: list[tuple[str, Mapping[str, Any]]]) -> str:
    payload = {
        "root": root,
        "includes": [{"path": name, "content": content} for name, content in includes],
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()
