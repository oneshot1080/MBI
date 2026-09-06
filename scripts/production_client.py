"""Shared production-composition entry point for operational scripts."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from mbi.composition.application import (
    Application,
    ApplicationFactory,
    build_profile_application,
)
from mbi.composition.builtins import create_builtin_registry
from mbi.configuration import load_production_config


def load_application(config_path: Path, environ: Mapping[str, str]) -> Application:
    """Load the one production bundle and assemble its configured application."""
    config = load_production_config(config_path, environ)
    return ApplicationFactory(create_builtin_registry(), config.runtime.state_directory).create(
        config
    )


def load_profile_application(
    profile_id: str,
    environ: Mapping[str, str],
    *,
    storage_path: Path | None = None,
    base_dir: Path | None = None,
) -> Application:
    """Load a profile by ID and assemble its configured application."""
    return build_profile_application(
        profile_id,
        environ,
        storage_path=storage_path,
        base_dir=base_dir,
    )
