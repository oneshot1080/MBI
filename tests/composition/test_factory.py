from __future__ import annotations

from dataclasses import replace
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from mti_digest.composition.factory import ApplicationFactory, create_builtin_registry
from mti_digest.composition.registry import ComponentResolutionError
from mti_digest.configuration.models import ApplicationSettings, ComponentSettings, RealtimeSettings, ServiceSettings, TriggeredSettings
from mti_digest.models import AppConfig, BatchConfig, CodexConfig, ReportConfig, TelegramConfig
from mti_digest.adapters.state.filesystem import FilesystemCheckpointStore


def _settings() -> ApplicationSettings:
    return ApplicationSettings(
        1,
        ServiceSettings("triggered", ZoneInfo("UTC"), (0,), TriggeredSettings("structured", 60, time(7), time(18), None), RealtimeSettings(time(8), time(19), time(7), time(8), "micro_batch", 10)),
        ComponentSettings("telegram", "codex", "telegram", "filesystem"), "a" * 64,
    )


def _config() -> AppConfig:
    return AppConfig("mti", ZoneInfo("UTC"), TelegramConfig(1, "hash", Path("session"), "source", "token", 1), BatchConfig(1, 1), CodexConfig(Path("codex"), "model", 1, 1), ReportConfig(1), (), "hash")


def test_factory_reports_unknown_component_path() -> None:
    settings = replace(_settings(), components=replace(_settings().components, source="missing"))

    with pytest.raises(ComponentResolutionError, match=r"components\.source.*missing"):
        ApplicationFactory(create_builtin_registry(), Path("state")).create(settings, _config())


def test_factory_selects_builtin_components_without_global_state() -> None:
    components = ApplicationFactory(create_builtin_registry(), Path("state")).create(_settings(), _config())

    assert type(components.source).__name__ == "TelegramMessageSource"
    assert type(components.analyzer).__name__ == "CodexAnalysisAdapter"
    assert isinstance(components.checkpoint_store, FilesystemCheckpointStore)
