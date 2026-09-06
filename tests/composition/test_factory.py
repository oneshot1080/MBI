from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from mbi.composition.application import ApplicationFactory
from mbi.composition.builtins import (
    SqliteCheckpointStore,
    SqliteRepositories,
    create_builtin_registry,
)
from mbi.composition.registry import ComponentResolutionError
from mbi.configuration.loader import load_profile_config


def _settings(profile_root: Path, environment: dict[str, str]):
    return load_profile_config(profile_root / "alpha", environment)


def test_factory_reports_unknown_component(
    profile_root: Path, profile_environment: dict[str, str]
) -> None:
    config = _settings(profile_root, profile_environment)
    config = replace(config, components=replace(config.components, source="missing"))

    with pytest.raises(ComponentResolutionError, match="unknown source: missing"):
        ApplicationFactory(create_builtin_registry()).create(config.metadata, config)


def test_factory_selects_builtin_components(
    profile_root: Path, profile_environment: dict[str, str]
) -> None:
    config = _settings(profile_root, profile_environment)
    application = ApplicationFactory(create_builtin_registry()).create(config.metadata, config)
    _request, dependencies = application._run_configuration(Mock(), False, None)

    assert isinstance(application._repositories, SqliteRepositories)
    assert type(dependencies.source).__name__ == "TelegramMessageSource"
    assert type(dependencies.analyzer).__name__ == "CodexAnalysisAdapter"
    assert isinstance(dependencies.checkpoints, SqliteCheckpointStore)


def test_registry_can_replace_analyzer_locally(
    profile_root: Path, profile_environment: dict[str, str]
) -> None:
    class FakeAnalyzer:
        pass

    registry = create_builtin_registry()
    registry.analyzers.register("fake", lambda _settings, _resilience, _work: FakeAnalyzer())
    config = _settings(profile_root, profile_environment)
    config = replace(
        config,
        components=replace(config.components, analyzer="fake"),
        providers={**config.providers, "fake": {}},
    )

    application = ApplicationFactory(registry).create(config.metadata, config)
    _request, dependencies = application._run_configuration(Mock(), False, None)

    assert type(dependencies.analyzer) is FakeAnalyzer


def test_report_directory_override_selects_store(
    profile_root: Path, profile_environment: dict[str, str]
) -> None:
    class FakeReportStore:
        def __init__(self, directory: Path, retention_days: int) -> None:
            self.directory = directory
            self.retention_days = retention_days

    registry = create_builtin_registry()
    registry.report_stores.register(
        "fake", lambda directory, retention_days: FakeReportStore(directory, retention_days)
    )
    config = _settings(profile_root, profile_environment)
    config = replace(config, components=replace(config.components, report_store="fake"))
    application = ApplicationFactory(registry).create(config.metadata, config)

    _request, dependencies = application._run_configuration(Mock(), False, Path("reports"))

    assert isinstance(dependencies.reports, FakeReportStore)
    assert dependencies.reports.directory == Path("reports")
