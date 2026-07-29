"""Shared production-composition entry point for operational scripts."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from mti_digest.composition.application import Application, ApplicationFactory
from mti_digest.composition.builtins import create_builtin_registry
from mti_digest.configuration import load_production_config


def load_application(config_path: Path, environ: Mapping[str, str]) -> Application:
    """Load the one production bundle and assemble its configured application."""
    config = load_production_config(config_path, environ)
    return ApplicationFactory(create_builtin_registry(), config.runtime.state_directory).create(
        config
    )
