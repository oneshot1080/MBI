from __future__ import annotations

from pathlib import Path

import pytest

from mti_digest.adapters.state.checkpoint import FilesystemCheckpointRepository
from mti_digest.composition.application import ApplicationFactory
from mti_digest.composition.builtins import create_builtin_registry
from mti_digest.composition.registry import ComponentResolutionError
from mti_digest.configuration.loader import load_production_config


def _settings():
    return load_production_config(
        Path("config/production.toml"),
        {
            "MTI_API_ID": "1",
            "MTI_API_HASH": "hash",
            "MTI_SOURCE_SESSION": "session",
            "MTI_SOURCE_CHANNEL": "source",
            "MTI_BOT_TOKEN": "token",
            "MTI_DESTINATION_CHAT": "1",
            "MTI_CODEX_BIN": "codex",
        },
    )


def test_factory_reports_unknown_component_path() -> None:
    from dataclasses import replace

    settings = replace(_settings(), components=replace(_settings().components, source="missing"))

    with pytest.raises(ComponentResolutionError, match=r"components\.source.*missing"):
        ApplicationFactory(create_builtin_registry(), Path("state")).create(settings)


def test_factory_selects_builtin_components_without_global_state() -> None:
    application = ApplicationFactory(create_builtin_registry(), Path("state")).create(_settings())

    assert type(application.source).__name__ == "TelegramMessageSource"
    assert type(application.analyzer).__name__ == "CodexAnalysisAdapter"
    assert isinstance(application.checkpoints, FilesystemCheckpointRepository)


def test_config_selects_a_fake_analyzer_registered_on_its_own_registry() -> None:
    class FakeAnalyzer:
        pass

    from dataclasses import replace

    registry = create_builtin_registry()
    registry.analyzers.register("fake", lambda _config: FakeAnalyzer())
    config = replace(_settings(), components=replace(_settings().components, analyzer="fake"))

    application = ApplicationFactory(registry, Path("state")).create(config)

    assert type(application.analyzer) is FakeAnalyzer
