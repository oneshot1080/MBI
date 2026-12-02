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
    AutoReportConfig,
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
    "providers.api.api_key": ("OPENAI_API_KEY", "MBI_API_KEY"),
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

_SETTINGS_SECTIONS = frozenset({
    "service",
    "pipeline",
    "incidents",
    "resilience",
    "retention",
    "auto_report",
    "runtime",
    "components",
})


def default_profile_runtime(profile_id: str) -> dict[str, str]:
    """Derive isolated default runtime paths for a profile ID."""
    return {
        "database": f"data/{profile_id}/state.sqlite",
        "work_directory": f"data/{profile_id}/work",
        "report_directory": f"data/{profile_id}/reports",
        "lock_directory": f"data/{profile_id}/locks",
    }


def default_profile_components() -> dict[str, str]:
    """Return standard pluggable component defaults for a profile."""
    return {
        "source": "telegram",
        "analyzer": "api",
        "renderer": "markdown",
        "publisher": "telegram",
        "state_store": "sqlite",
        "report_store": "filesystem",
    }


def read_profile_section(profile_directory: Path, section: str) -> dict[str, Any]:
    """Read a configuration section from either the 4-file bundle or legacy per-section TOML."""
    candidates: list[Path] = []
    if section in {"profile", "providers"}:
        candidates.append(profile_directory / "profile.toml")
    elif section in _SETTINGS_SECTIONS:
        candidates.append(profile_directory / "settings.toml")
    elif section == "rules":
        candidates.append(profile_directory / "rules.toml")
    candidates.append(profile_directory / f"{section}.toml")

    for path in candidates:
        if not path.is_file():
            continue
        try:
            parsed = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        if isinstance(parsed, dict) and isinstance(parsed.get(section), dict):
            return dict(parsed[section])

    if section == "runtime":
        return default_profile_runtime(profile_directory.name)
    if section == "components":
        return default_profile_components()
    return {}


def load_profile_config(
    profile_directory: Path, environ: Mapping[str, str] | None = None
) -> ProfileConfig:
    """Load one complete profile from consolidated 4-file bundle (or legacy multi-file bundle)."""
    environment = os.environ if environ is None else environ
    metadata = load_profile(profile_directory.parent, profile_directory.name)
    _validate_profile_summary_contract(profile_directory)
    documents: dict[str, Mapping[str, Any]] = {}
    hash_input: list[tuple[str, Mapping[str, Any]]] = []

    settings_path = profile_directory / "settings.toml"
    if settings_path.is_file():
        profile_doc = _document(profile_directory / "profile.toml")
        _unknown("profile.toml", profile_doc, {"profile", "providers"})
        settings_doc = _document(settings_path)
        _unknown("settings.toml", settings_doc, set(_SETTINGS_SECTIONS))
        rules_doc = _document(profile_directory / "rules.toml")
        _unknown("rules.toml", rules_doc, {"rules"})

        if "providers" in profile_doc:
            documents["providers"] = _table(profile_doc, "providers")
        else:
            prov_doc = _document(profile_directory / "providers.toml")
            _unknown("providers.toml", prov_doc, {"providers"})
            documents["providers"] = _table(prov_doc, "providers")

        documents["service"] = _table(settings_doc, "service")
        documents["pipeline"] = _table(settings_doc, "pipeline") if "pipeline" in settings_doc else {
            "messages_per_batch": 10,
            "max_characters": 250000,
            "emit_batch_report": False,
        }
        documents["incidents"] = _table(settings_doc, "incidents") if "incidents" in settings_doc else {
            "mode": "enforce",
            "identity_threshold": 0.95,
            "duplicate_threshold": 0.98,
            "entity_aliases": {},
        }
        documents["resilience"] = _table(settings_doc, "resilience") if "resilience" in settings_doc else {
            "delivery_max_attempts": 3,
            "delivery_retry_delay_seconds": 2.0,
        }
        documents["retention"] = _table(settings_doc, "retention") if "retention" in settings_doc else {
            "report_days": 30,
        }
        documents["auto_report"] = _table(settings_doc, "auto_report") if "auto_report" in settings_doc else {}
        documents["runtime"] = (
            _table(settings_doc, "runtime")
            if "runtime" in settings_doc
            else default_profile_runtime(metadata.id)
        )
        documents["components"] = (
            _table(settings_doc, "components")
            if "components" in settings_doc
            else default_profile_components()
        )
        documents["rules"] = _table(rules_doc, "rules")

        hash_input.extend([
            ("profile.toml", profile_doc),
            ("settings.toml", settings_doc),
            ("rules.toml", rules_doc),
        ])
    else:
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
        auto_report=_auto_report(documents.get("auto_report", {})),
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
    if active_days is None:
        days = tuple(range(7))
    else:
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
    trigger = (
        _trigger(_table(raw, "trigger"))
        if "trigger" in raw
        else TriggerSchedule("structured", 60, time(7, 0), time(18, 0), None)
    )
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
            "evening_report_at",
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
    continuous = _bool(raw, "continuous", "service.realtime.continuous") if "continuous" in raw else False
    active_start = (
        _time(raw, "active_start", "service.realtime.active_start")
        if "active_start" in raw
        else time(8, 0)
    )
    active_end = (
        _time(raw, "active_end", "service.realtime.active_end")
        if "active_end" in raw
        else time(19, 0)
    )
    overnight_at = (
        _time(raw, "overnight_report_at", "service.realtime.overnight_report_at")
        if "overnight_report_at" in raw
        else time(7, 0)
    )
    morning_at = (
        _time(raw, "morning_report_at", "service.realtime.morning_report_at")
        if "morning_report_at" in raw
        else time(8, 0)
    )
    evening_at = (
        _time(raw, "evening_report_at", "service.realtime.evening_report_at")
        if "evening_report_at" in raw
        else time(18, 0)
    )
    return RealtimeSchedule(
        active_start,
        active_end,
        overnight_at,
        morning_at,
        cast(DispatchPolicy, policy),
        (
            _positive_int(
                raw, "micro_batch_interval_minutes", "service.realtime.micro_batch_interval_minutes"
            )
            if "micro_batch_interval_minutes" in raw
            else 15
        ),
        continuous,
        (
            _positive_int(
                raw, "micro_batch_max_messages", "service.realtime.micro_batch_max_messages"
            )
            if "micro_batch_max_messages" in raw
            else 0
        ),
        float(raw.get("debounce_seconds", 20.0)),
        float(raw.get("max_debounce_seconds", 60.0)),
        evening_at,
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
    "analyzer": {"api", "fallback", "composite"},
    "renderer": {"markdown"},
    "publisher": {"telegram"},
    "state_store": {"filesystem", "sqlite"},
    "report_store": {"filesystem"},
}

SUPPORTED_PROVIDERS: set[str] = {
    "api", "telegram", "fallback", "composite"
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


_PREPROCESSORS = frozenset({"none", "x_mti_news"})
_INCIDENT_ID_PREFIX_RE = re.compile(r"^[a-z][a-z0-9_-]{1,15}$")


def _pipeline(raw: Mapping[str, Any]) -> PipelineConfig:
    _unknown(
        "pipeline",
        raw,
        {
            "messages_per_batch",
            "max_characters",
            "emit_batch_report",
            "preprocessor",
            "dedup_window_hours",
            "dedup_similarity_threshold",
            "negative_sample_rate",
        },
    )
    preprocessor = _string(raw, "preprocessor", "pipeline.preprocessor") if "preprocessor" in raw else "none"
    if preprocessor not in _PREPROCESSORS:
        raise ConfigValueError(
            f"pipeline.preprocessor must be one of {sorted(_PREPROCESSORS)}"
        )
    dedup_window_hours = (
        _positive_int(raw, "dedup_window_hours", "pipeline.dedup_window_hours")
        if "dedup_window_hours" in raw
        else 48
    )
    dedup_similarity_threshold = (
        _positive_float(raw, "dedup_similarity_threshold", "pipeline.dedup_similarity_threshold")
        if "dedup_similarity_threshold" in raw
        else 0.62
    )
    if dedup_similarity_threshold > 1.0:
        raise ConfigValueError("pipeline.dedup_similarity_threshold must be between 0 and 1")
    negative_sample_rate = (
        _threshold(raw, "negative_sample_rate", "pipeline.negative_sample_rate")
        if "negative_sample_rate" in raw
        else 0.12
    )
    return PipelineConfig(
        _positive_int(raw, "messages_per_batch", "pipeline.messages_per_batch"),
        _positive_int(raw, "max_characters", "pipeline.max_characters"),
        _bool(raw, "emit_batch_report", "pipeline.emit_batch_report") if "emit_batch_report" in raw else True,
        preprocessor=preprocessor,
        dedup_window_hours=dedup_window_hours,
        dedup_similarity_threshold=dedup_similarity_threshold,
        negative_sample_rate=negative_sample_rate,
    )


def _providers(raw: Mapping[str, Any]) -> ProvidersConfig:
    _unknown("providers", raw, SUPPORTED_PROVIDERS)
    telegram = _table(raw, "telegram", "providers.telegram")
    _unknown(
        "providers.telegram",
        telegram,
        {"api_id", "api_hash", "session", "source_channel", "bot_token", "destination_chat"},
    )
    if "api" in raw:
        api = _table(raw, "api", "providers.api")
        _unknown(
            "providers.api",
            api,
            {"models_file", "base_url", "api_key", "timeout_seconds", "cooldown_seconds", "model"},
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
    )


def _rules_config(raw: Mapping[str, Any]) -> RulesConfig:  # noqa: C901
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
            {
                "id",
                "enabled",
                "priority",
                "description",
                "criteria",
                "dedup",
                "admission",
                "attention",
                "exclusive",
                "category",
            },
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
        category = item.get("category", "auto")
        if category not in {"auto", "vulnerability", "campaign"}:
            raise ConfigValueError(f"{path}.category must be auto, vulnerability, or campaign")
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
                cast(Any, category),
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
        codex_timeout_seconds=(
            _positive_int(raw, "codex_timeout_seconds", "resilience.codex_timeout_seconds")
            if "codex_timeout_seconds" in raw
            else 1200
        ),
        codex_max_attempts=(
            _positive_int(raw, "codex_max_attempts", "resilience.codex_max_attempts")
            if "codex_max_attempts" in raw
            else 3
        ),
        delivery_max_attempts=(
            _positive_int(raw, "delivery_max_attempts", "resilience.delivery_max_attempts")
            if "delivery_max_attempts" in raw
            else 3
        ),
        delivery_retry_delay_seconds=(
            _positive_float(
                raw, "delivery_retry_delay_seconds", "resilience.delivery_retry_delay_seconds"
            )
            if "delivery_retry_delay_seconds" in raw
            else 2.0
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


def _auto_report(raw: Mapping[str, Any]) -> AutoReportConfig:
    _unknown(
        "auto_report",
        raw,
        {"enabled", "vendor_patch_min_cves", "malware_min_chars", "max_concurrency", "ai_provider"},
    )
    enabled = _bool(raw, "enabled", "auto_report.enabled") if "enabled" in raw else False
    vendor_patch_min_cves = (
        _positive_int(raw, "vendor_patch_min_cves", "auto_report.vendor_patch_min_cves")
        if "vendor_patch_min_cves" in raw
        else 4
    )
    malware_min_chars = (
        _positive_int(raw, "malware_min_chars", "auto_report.malware_min_chars")
        if "malware_min_chars" in raw
        else 1200
    )
    max_concurrency = (
        _positive_int(raw, "max_concurrency", "auto_report.max_concurrency")
        if "max_concurrency" in raw
        else 1
    )
    ai_provider = _optional_string(raw, "ai_provider", "auto_report.ai_provider")
    return AutoReportConfig(
        enabled=enabled,
        vendor_patch_min_cves=vendor_patch_min_cves,
        malware_min_chars=malware_min_chars,
        max_concurrency=max_concurrency,
        ai_provider=ai_provider,
    )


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
            "incident_id_prefix",
        },
    )
    incident_id_prefix = (
        _string(raw, "incident_id_prefix", "incidents.incident_id_prefix")
        if "incident_id_prefix" in raw
        else "inc"
    )
    if not _INCIDENT_ID_PREFIX_RE.fullmatch(incident_id_prefix):
        raise ConfigValueError(
            "incidents.incident_id_prefix must match ^[a-z][a-z0-9_-]{1,15}$"
        )
    mode = _string(raw, "mode", "incidents.mode")
    if mode not in {"shadow", "enforce"}:
        raise ConfigValueError("incidents.mode must be shadow or enforce")
    aliases = _table(raw, "entity_aliases", "incidents.entity_aliases") if "entity_aliases" in raw else {}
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
        incident_id_prefix=incident_id_prefix,
    )


def _dedup(raw: Any, path: str) -> DedupPolicy:  # noqa: C901
    if not isinstance(raw, dict):
        raise ConfigValueError(f"{path} must be a table")
    _unknown(
        path,
        raw,
        {
            "enabled",
            "ttl_hours",
            "secondary_ttl_hours",
            "identity_fields",
            "identity_key_groups",
            "material_fact_types",
            "authoritative_sources",
        },
    )
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigValueError(f"{path}.enabled must be boolean")
    ttl = raw.get("ttl_hours", "unlimited")
    if isinstance(ttl, bool) or not (ttl == "unlimited" or (isinstance(ttl, int) and ttl > 0)):
        raise ConfigValueError(f"{path}.ttl_hours must be a positive integer or 'unlimited'")
    secondary_ttl_raw = raw.get("secondary_ttl_hours")
    if secondary_ttl_raw is not None:
        if isinstance(secondary_ttl_raw, bool) or not isinstance(secondary_ttl_raw, int) or secondary_ttl_raw <= 0:
            raise ConfigValueError(f"{path}.secondary_ttl_hours must be a positive integer")
    identity_raw = raw.get("identity_fields", [])
    if not isinstance(identity_raw, list) or not all(isinstance(item, str) and item.strip() for item in identity_raw):
        raise ConfigValueError(f"{path}.identity_fields must be a string array")
    identity = tuple(identity_raw)
    if len(identity) != len(set(identity)):
        raise ConfigValueError(f"{path}.identity_fields must not contain duplicates")
    groups_raw = raw.get("identity_key_groups", [])
    if not isinstance(groups_raw, list):
        raise ConfigValueError(f"{path}.identity_key_groups must be a list of string arrays")
    parsed_groups: list[tuple[str, ...]] = []
    for idx, grp in enumerate(groups_raw):
        if (
            not isinstance(grp, list)
            or not grp
            or not all(isinstance(item, str) and item.strip() for item in grp)
        ):
            raise ConfigValueError(f"{path}.identity_key_groups[{idx}] must be a non-empty string array")
        if len(grp) != len(set(grp)):
            raise ConfigValueError(f"{path}.identity_key_groups[{idx}] must not contain duplicates")
        parsed_groups.append(tuple(grp))
    key_groups = tuple(parsed_groups)
    if not identity and key_groups:
        ordered_union = []
        seen_fields: set[str] = set()
        for grp in key_groups:
            for item in grp:
                if item not in seen_fields:
                    seen_fields.add(item)
                    ordered_union.append(item)
        identity = tuple(ordered_union)
    def _optional_strings(name: str) -> tuple[str, ...]:
        values = raw.get(name, [])
        if not isinstance(values, list) or not all(isinstance(item, str) and item.strip() for item in values):
            raise ConfigValueError(f"{path}.{name} must be a string array")
        if len(values) != len(set(values)):
            raise ConfigValueError(f"{path}.{name} must not contain duplicates")
        return tuple(values)
    facts = _optional_strings("material_fact_types")
    authorities = _optional_strings("authoritative_sources")
    if enabled and not identity and not key_groups:
        raise ConfigValueError(f"{path}.identity_fields must be non-empty when dedup is enabled")
    return DedupPolicy(enabled, ttl, identity, facts, authorities, key_groups, secondary_ttl_raw)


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
    return cast(Mapping[str, tuple[str, ...]], _freeze(values))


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
