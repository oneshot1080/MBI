"""Single composition root for the config-selected application graph."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from mti_digest.composition.factory import ApplicationComponents, ApplicationFactory, create_builtin_registry
from mti_digest.config import load_config
from mti_digest.configuration.loader import load_settings
from mti_digest.configuration.models import ApplicationSettings
from mti_digest.models import AppConfig


@dataclass(frozen=True, slots=True)
class Application:
    settings: ApplicationSettings
    config: AppConfig
    components: ApplicationComponents


def build_application(
    config_path: Path,
    environ: Mapping[str, str],
    *,
    state_dir: Path,
) -> Application:
    """Validate config once and construct the only concrete object graph."""
    settings = load_settings(config_path)
    config = load_config(config_path, environ)
    components = ApplicationFactory(create_builtin_registry(), state_dir).create(settings, config)
    return Application(settings, config, components)
