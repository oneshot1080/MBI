"""Concrete component selection; this is the only provider-aware factory."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mti_digest.adapters.source.telegram import TelegramMessageSource
from mti_digest.adapters.state.filesystem import FilesystemCheckpointStore
from mti_digest.adapters.analysis.codex import CodexAnalysisAdapter
from mti_digest.adapters.publishing.telegram import TelegramReportPublisher
from mti_digest.adapters.report.filesystem import FilesystemReportAdapter
from mti_digest.adapters.report.markdown import MarkdownReportAdapter
from mti_digest.application.digest_processor import DigestProcessor
from mti_digest.pipeline import DigestPipeline
from mti_digest.composition.registry import ComponentRegistry
from mti_digest.configuration.models import ApplicationSettings
from mti_digest.models import AppConfig


@dataclass(frozen=True, slots=True)
class ApplicationComponents:
    source: object
    analyzer: object
    publisher_builder: object
    checkpoint_store: object


class ApplicationFactory:
    def __init__(self, registry: ComponentRegistry, state_dir: Path) -> None:
        self._registry = registry
        self._state_dir = state_dir

    def create(self, settings: ApplicationSettings, config: AppConfig) -> ApplicationComponents:
        return ApplicationComponents(
            source=self._registry.sources.resolve(settings.components.source)(config),
            analyzer=self._registry.analyzers.resolve(settings.components.analyzer)(config),
            publisher_builder=self._registry.publishers.resolve(settings.components.publisher),
            checkpoint_store=self._registry.state_stores.resolve(settings.components.state_store)(self._state_dir),
        )

    def create_legacy_pipeline(self, components: ApplicationComponents, config: AppConfig, *, report_dir: Path, http: Any) -> DigestPipeline:
        """Temporary bridge while the pipeline service is moved into application."""
        publisher = components.publisher_builder(config, http=http)
        return DigestPipeline(
            config,
            components.source.legacy_source,
            components.checkpoint_store,
            components.analyzer,
            publisher,
            report_dir=report_dir,
        )

    def create_bootstrap_pipeline(self, components: ApplicationComponents, config: AppConfig, *, report_dir: Path) -> DigestPipeline:
        return DigestPipeline(
            config,
            components.source.legacy_source,
            components.checkpoint_store,
            None,
            None,
            report_dir=report_dir,
        )

    def create_digest_processor(self, components: ApplicationComponents, config: AppConfig, *, report_dir: Path, http: Any) -> DigestProcessor:
        return DigestProcessor(
            config,
            components.analyzer,
            MarkdownReportAdapter(),
            FilesystemReportAdapter(report_dir),
            components.publisher_builder(config, http=http),
            components.checkpoint_store,
            report_dir,
        )


def create_builtin_registry() -> ComponentRegistry:
    registry = ComponentRegistry()
    registry.sources.register("telegram", lambda config: TelegramMessageSource(config.telegram))
    registry.analyzers.register("codex", CodexAnalysisAdapter)
    registry.publishers.register("telegram", lambda config, http: TelegramReportPublisher(config.telegram, http=http, delivery=config.delivery))
    registry.state_stores.register("filesystem", FilesystemCheckpointStore)
    return registry
