from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest

from mti_digest.composition.application import ApplicationFactory
from mti_digest.composition.builtins import (
    SqliteCheckpointStore,
    SqliteRepositories,
    create_builtin_registry,
)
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


def test_components_toml_activates_the_sqlite_state_foundation() -> None:
    assert _settings().components.state_store == "sqlite"


def test_factory_builds_sqlite_state_repositories(tmp_path: Path) -> None:
    application = ApplicationFactory(create_builtin_registry(), tmp_path).create(_settings())
    _request, dependencies = application._run_configuration(Mock(), False, None)

    assert isinstance(application._repositories, SqliteRepositories)
    assert isinstance(dependencies.checkpoints, SqliteCheckpointStore)
    assert (tmp_path / "mti-state.sqlite").exists()


def test_factory_selects_builtin_components_without_global_state(tmp_path: Path) -> None:
    application = ApplicationFactory(create_builtin_registry(), tmp_path).create(_settings())
    _request, dependencies = application._run_configuration(Mock(), False, None)

    assert type(dependencies.source).__name__ == "TelegramMessageSource"
    assert type(dependencies.analyzer).__name__ == "CodexAnalysisAdapter"
    assert isinstance(dependencies.checkpoints, SqliteCheckpointStore)


def test_config_selects_a_fake_analyzer_registered_on_its_own_registry(tmp_path: Path) -> None:
    class FakeAnalyzer:
        pass

    from dataclasses import replace

    registry = create_builtin_registry()
    registry.analyzers.register("fake", lambda _config: FakeAnalyzer())
    config = replace(_settings(), components=replace(_settings().components, analyzer="fake"))

    application = ApplicationFactory(registry, tmp_path).create(config)
    _request, dependencies = application._run_configuration(Mock(), False, None)

    assert type(dependencies.analyzer) is FakeAnalyzer


def test_config_selects_report_store_for_the_requested_report_directory() -> None:
    """A CLI report-directory override must control the file store, not only run artifacts."""

    class FakeReportStore:
        def __init__(self, directory: Path, retention_days: int) -> None:
            self.directory = directory
            self.retention_days = retention_days

    from dataclasses import replace

    registry = create_builtin_registry()
    registry.report_stores.register(
        "fake", lambda directory, retention_days: FakeReportStore(directory, retention_days)
    )
    config = replace(_settings(), components=replace(_settings().components, report_store="fake"))
    application = ApplicationFactory(registry, Path("state")).create(config)

    _request, dependencies = application._run_configuration(
        Mock(), False, Path("requested-reports")
    )

    assert isinstance(dependencies.reports, FakeReportStore)
    assert dependencies.reports.directory == Path("requested-reports")
    assert dependencies.reports.retention_days == config.retention.report_days
