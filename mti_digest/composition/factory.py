"""Concrete component selection; this is the only provider-aware factory."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

import aiohttp

from mti_digest.adapters.source.telegram import TelegramMessageSource
from mti_digest.adapters.state.filesystem import FilesystemCheckpointStore, FilesystemRunLock
from mti_digest.adapters.analysis.codex import CodexAnalysisAdapter
from mti_digest.adapters.publishing.telegram import TelegramReportPublisher
from mti_digest.adapters.report.filesystem import FilesystemReportAdapter
from mti_digest.adapters.report.markdown import MarkdownReportAdapter
from mti_digest.application.ports import Analyzer, CheckpointStore, RealtimeMessageSource, ReportPublisher
from mti_digest.application.run_digest import RunDigestDependencies, RunDigestRequest
from mti_digest.composition.registry import ComponentRegistry
from mti_digest.configuration.models import ProductionConfig
from mti_digest.domain.models import AnalysisPolicy, AnalysisRule, BatchWindow, JsonValue


@dataclass(frozen=True, slots=True)
class ApplicationComponents:
    source: RealtimeMessageSource
    analyzer: Analyzer
    publisher_builder: "PublisherBuilder"
    checkpoint_store: CheckpointStore


class PublisherBuilder(Protocol):
    def __call__(self, config: ProductionConfig, http: aiohttp.ClientSession) -> ReportPublisher: ...


@dataclass(frozen=True, slots=True)
class ConfiguredRun:
    request: RunDigestRequest
    dependencies: RunDigestDependencies


class ApplicationFactory:
    def __init__(self, registry: ComponentRegistry, state_dir: Path) -> None:
        self._registry = registry
        self._state_dir = state_dir

    def create(self, settings: ProductionConfig) -> ApplicationComponents:
        return ApplicationComponents(
            source=self._registry.sources.resolve(settings.components.source)(settings),
            analyzer=self._registry.analyzers.resolve(settings.components.analyzer)(settings),
            publisher_builder=self._registry.publishers.resolve(settings.components.publisher),
            checkpoint_store=self._registry.state_stores.resolve(settings.components.state_store)(self._state_dir),
        )

    def create_run(
        self, components: ApplicationComponents, config: ProductionConfig, *, report_dir: Path,
        http: aiohttp.ClientSession, dry_run: bool = False,
    ) -> ConfiguredRun:
        policy = _analysis_policy(config)
        return ConfiguredRun(
            RunDigestRequest(
                policy=policy,
                batch=BatchWindow(config.pipeline.messages_per_batch, config.pipeline.max_characters),
                timezone=config.service.timezone,
                report_dir=report_dir,
                lock_path=self._state_dir / "run.lock",
                retention_days=config.retention.report_days,
                dry_run=dry_run,
            ),
            RunDigestDependencies(
                source=components.source,
                checkpoints=components.checkpoint_store,
                manifests=components.checkpoint_store,
                lock_factory=FilesystemRunLock,
                analyzer=components.analyzer,
                renderer=MarkdownReportAdapter(),
                reports=FilesystemReportAdapter(report_dir),
                publisher=components.publisher_builder(config, http),
                clock=lambda: datetime.now(UTC),
            ),
        )


def create_builtin_registry() -> ComponentRegistry:
    registry = ComponentRegistry()
    registry.sources.register("telegram", lambda config: TelegramMessageSource(config.providers.telegram))
    registry.analyzers.register("codex", CodexAnalysisAdapter)
    registry.publishers.register("telegram", lambda config, http: TelegramReportPublisher(config.providers.telegram, http=http, max_attempts=config.resilience.delivery_max_attempts, retry_delay_seconds=config.resilience.delivery_retry_delay_seconds))
    registry.state_stores.register("filesystem", FilesystemCheckpointStore)
    return registry


def _analysis_policy(config: ProductionConfig) -> AnalysisPolicy:
    return AnalysisPolicy(
        rules_hash=config.bundle_hash,
        rules=tuple(
            AnalysisRule(rule.id, rule.priority, rule.description, _json_mapping(rule.criteria))
            for rule in config.rules.rules
            if rule.enabled
        ),
        catalogs=_json_mapping(config.rules.catalogs),
        priorities=MappingProxyType(dict(config.rules.priorities)),
        evidence_policy=_json_mapping(config.rules.evidence_policy),
    )


def _json_mapping(values: object) -> MappingProxyType[str, JsonValue]:
    if not isinstance(values, dict) and not hasattr(values, "items"):
        raise ValueError("configured JSON value must be a mapping")
    return MappingProxyType({str(key): _json_value(value) for key, value in values.items()})


def _json_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (tuple, list)):
        return tuple(_json_value(item) for item in value)
    if hasattr(value, "items"):
        return _json_mapping(value)
    raise ValueError(f"unsupported configured JSON value: {type(value).__name__}")
