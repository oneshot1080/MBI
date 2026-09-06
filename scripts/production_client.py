"""Shared production-composition entry point for operational scripts."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from mbi.composition.application import (
    Application,
    build_profile_application,
)


def load_application(config_path: Path, environ: Mapping[str, str]) -> Application:
    """Legacy entry point; raises error."""
    raise NotImplementedError(
        "Single-bundle load_application is removed; use load_profile_application"
    )


def load_profile_application(
    profile_id: str,
    environ: Mapping[str, str],
    *,
    config_root: Path = Path("config/profiles"),
) -> Application:
    """Load a profile by ID and assemble its configured application."""
    return build_profile_application(
        profile_id,
        environ,
        config_root=config_root,
    )
