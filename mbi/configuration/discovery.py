"""Deterministic discovery of self-contained profile directories."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from mbi.domain.profile import ProfileMetadata
from mbi.errors import ConfigError

_PROFILE_ID = re.compile(r"[a-z0-9][a-z0-9_-]*")


def discover_profiles(root: Path) -> tuple[ProfileMetadata, ...]:
    """Return manifests ordered by directory name; no profiles are implicit."""
    profiles = tuple(_load_manifest(path) for path in sorted(root.glob("*/profile.toml")))
    ids = [profile.id for profile in profiles]
    if len(ids) != len(set(ids)):
        raise ConfigError("profile ids must be unique")
    return profiles


def load_profile(root: Path, profile_id: str) -> ProfileMetadata:
    """Load a discovered profile by exact ID."""
    try:
        return {profile.id: profile for profile in discover_profiles(root)}[profile_id]
    except KeyError as error:
        raise ConfigError(f"unknown profile: {profile_id}") from error


def _load_manifest(path: Path) -> ProfileMetadata:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))["profile"]
        if not isinstance(raw, dict):
            raise TypeError
        profile = ProfileMetadata(
            id=_string(raw, "id"),
            name=_string(raw, "name"),
            domain=_string(raw, "domain"),
            description=_string(raw, "description"),
            enabled=_boolean(raw, "enabled"),
            config_version=_integer(raw, "config_version"),
        )
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"invalid profile manifest: {path}") from error
    if not _PROFILE_ID.fullmatch(profile.id):
        raise ConfigError(f"invalid profile id: {profile.id}")
    if path.parent.name != profile.id:
        raise ConfigError(f"profile directory must match id: {profile.id}")
    return profile


def _string(values: dict[str, Any], name: str) -> str:
    value = values[name]
    if not isinstance(value, str) or not value.strip():
        raise TypeError
    return value.strip()


def _boolean(values: dict[str, Any], name: str) -> bool:
    value = values[name]
    if not isinstance(value, bool):
        raise TypeError
    return value


def _integer(values: dict[str, Any], name: str) -> int:
    value = values[name]
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise TypeError
    return value
