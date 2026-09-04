"""Config bundle helpers for the admin UI."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

BUNDLE_FILES: tuple[str, ...] = (
    "production.toml",
    "service.toml",
    "runtime.toml",
    "components.toml",
    "pipeline.toml",
    "providers.toml",
    "mti_digest_rules.toml",
    "resilience.toml",
    "retention.toml",
    "incidents.toml",
)

_DEFAULT_STATE_ROOT = Path("/var/lib/mti-digest")
_STATE_DIR_ENV = "MTI_STATE_DIR"


def bundle_file_path(config_path: Path, name: str) -> Path:
    """Resolve one bundle member relative to the entrypoint config."""
    return config_path.parent / name


def read_bundle_file(config_path: Path, name: str) -> str:
    """Read one TOML bundle member as text."""
    return bundle_file_path(config_path, name).read_text(encoding="utf-8")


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
