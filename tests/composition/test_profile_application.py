"""Tests for profile-aware application factory and bootstrap functions."""

from __future__ import annotations

from pathlib import Path

import pytest

from mti_digest.composition.application import (
    ApplicationFactory,
    build_profile_application,
)
from mti_digest.composition.builtins import create_builtin_registry
from mti_digest.configuration.loader import load_production_config
from mti_digest.configuration.profiles import DEFAULT_PROFILES
from mti_digest.errors import ConfigError

ENV = {
    "MTI_API_ID": "1",
    "MTI_API_HASH": "hash",
    "MTI_SOURCE_SESSION": "session",
    "MTI_SOURCE_CHANNEL": "source",
    "MTI_BOT_TOKEN": "token",
    "MTI_DESTINATION_CHAT": "1",
    "MTI_CODEX_BIN": "codex",
    "SNI_SOURCE_CHANNEL": "sni_source",
    "SNI_DESTINATION_CHAT": "sni_dest",
}


def test_factory_assigns_profile_to_application(tmp_path: Path) -> None:
    config = load_production_config(Path("config/production.toml"), ENV)
    profile = DEFAULT_PROFILES[0]
    app = ApplicationFactory(create_builtin_registry(), tmp_path).create(config, profile=profile)

    assert app.profile is profile
    assert app.profile_id == "mti"


def test_factory_default_profile_is_none(tmp_path: Path) -> None:
    config = load_production_config(Path("config/production.toml"), ENV)
    app = ApplicationFactory(create_builtin_registry(), tmp_path).create(config)

    assert app.profile is None
    assert app.profile_id == "mti"


def test_build_profile_application_mti(tmp_path: Path) -> None:
    env = dict(ENV)
    env["MTI_STATE_DIR"] = str(tmp_path)
    app = build_profile_application("mti", environ=env)

    assert app.profile is not None
    assert app.profile.id == "mti"
    assert app.profile_id == "mti"
    assert app.config is not None


def test_build_profile_application_unknown_raises_error() -> None:
    with pytest.raises(ConfigError, match="unknown channel profile"):
        build_profile_application("non_existent_profile_xyz", environ=ENV)
