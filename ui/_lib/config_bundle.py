"""Config bundle helpers for the admin UI."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path

BUNDLE_FILES: tuple[str, ...] = (
    "service.toml",
    "runtime.toml",
    "components.toml",
    "pipeline.toml",
    "providers.toml",
    "mti_digest_rules.toml",
    "sni_service_rules.toml",
    "resilience.toml",
    "retention.toml",
    "incidents.toml",
)

_DEFAULT_STATE_ROOT = Path("/var/lib/mti-digest")
_STATE_DIR_ENV = "MTI_STATE_DIR"
_CONFIG_ENVIRONMENT_NAMES = (
    "MTI_API_ID",
    "MTI_API_HASH",
    "MTI_SOURCE_SESSION",
    "MTI_SOURCE_CHANNEL",
    "MTI_BOT_TOKEN",
    "MTI_DESTINATION_CHAT",
    "MTI_CODEX_BIN",
)


def bundle_file_path(config_path: Path, name: str) -> Path:
    """Resolve one bundle member relative to the entrypoint config."""
    return config_path.parent / name


def read_bundle_file(config_path: Path, name: str) -> str:
    """Read one TOML bundle member as text."""
    return declared_member(config_path, name).read_text(encoding="utf-8")


def declared_members(config_path: Path) -> tuple[str, ...]:
    """Return the fixed UI member names declared by the production entrypoint."""
    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ValueError("production configuration is invalid") from error
    includes = document.get("includes")
    if not isinstance(includes, list) or any(not isinstance(item, str) for item in includes):
        raise ValueError("production configuration includes are invalid")
    return tuple(name for name in BUNDLE_FILES if name in includes)


def declared_member(config_path: Path, name: str) -> Path:
    """Resolve one statically approved member that the entrypoint declares."""
    if name not in declared_members(config_path):
        raise ValueError("configuration member is not declared")
    target = bundle_file_path(config_path, name)
    if target.is_symlink() or target.parent != config_path.parent:
        raise ValueError("configuration member is unsafe")
    return target


def is_safe_config_text(content: str, environ: Mapping[str, str]) -> bool:
    """Allow source display only when it contains no resolved configuration values."""
    return "\x00" not in content and not any(
        value and value in content
        for name in _CONFIG_ENVIRONMENT_NAMES
        if (value := environ.get(name)) is not None
    )


def resolve_state_dir(configured: str, environ: Mapping[str, str]) -> Path:
    """Resolve the effective state directory without touching secrets."""
    if configured.strip():
        return Path(configured.strip())
    raw = environ.get(_STATE_DIR_ENV, str(_DEFAULT_STATE_ROOT))
    return Path(raw) if raw.strip() else _DEFAULT_STATE_ROOT


def summarize_config(config_path: Path, environ: Mapping[str, str]) -> dict[str, str]:
    """Load the typed production config and return display-safe summary."""
    from mti_digest.configuration.loader import load_production_config

    config = load_production_config(config_path, environ)
    return {
        "mode": str(config.service.mode),
        "state_directory": str(config.runtime.state_directory),
        "incident_mode": str(config.incidents.mode),
    }
