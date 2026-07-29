"""Deployment entrypoint: load one config bundle and assemble one application."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from mti_digest.composition.application import Application, ApplicationFactory
from mti_digest.composition.builtins import create_builtin_registry
from mti_digest.configuration.loader import load_production_config
from mti_digest.configuration.models import ProductionConfig


def assemble_application(config: ProductionConfig, *, state_dir: Path) -> Application:
    """Assemble the object graph after configuration has already been loaded."""
    return ApplicationFactory(create_builtin_registry(), state_dir).create(config)


def build_application(
    config_path: Path,
    environ: Mapping[str, str],
    *,
    state_dir: Path,
) -> Application:
    """Load and validate the production bundle exactly once."""
    return assemble_application(load_production_config(config_path, environ), state_dir=state_dir)


__all__ = ["Application", "assemble_application", "build_application"]
