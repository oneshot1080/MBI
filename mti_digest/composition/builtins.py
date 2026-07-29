"""The sole registration site for production adapter implementations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import aiohttp

from mti_digest.adapters.analysis.codex import CodexAnalysisAdapter
from mti_digest.adapters.publishing.telegram import TelegramReportPublisher
from mti_digest.adapters.report.filesystem import FilesystemReportAdapter
from mti_digest.adapters.report.markdown import MarkdownReportAdapter
from mti_digest.adapters.source.telegram import TelegramMessageSource
from mti_digest.adapters.state.checkpoint import (
    FilesystemCheckpointRepository,
)
from mti_digest.adapters.state.manifest import FilesystemRunManifestRepository
from mti_digest.application.ports import (
    Analyzer,
    ReportPublisher,
    ReportStore,
    RunManifestStore,
)
from mti_digest.composition.registry import (
    CheckpointRepository,
    ComponentRegistry,
    StateRepositories,
)
from mti_digest.configuration.models import ProductionConfig
from mti_digest.runtime.dispatch import (
    ImmediateDispatchPolicy,
    MicroBatchDispatchPolicy,
)


@dataclass(frozen=True, slots=True)
class FilesystemRepositories:
    checkpoints: CheckpointRepository
    manifests: RunManifestStore


def create_builtin_registry() -> ComponentRegistry:
    """Create a fresh registry; it is safe to customize per application instance."""
    registry = ComponentRegistry()
    registry.sources.register("telegram", _telegram_source)
    registry.analyzers.register("codex", _codex_analyzer)
    registry.renderers.register("markdown", lambda _config: MarkdownReportAdapter())
    registry.publishers.register("telegram", _telegram_publisher)
    registry.state_stores.register("filesystem", _filesystem_repositories)
    registry.report_stores.register("filesystem", _filesystem_report_store)
    registry.dispatch_policies.register("immediate", lambda _config: ImmediateDispatchPolicy())
    registry.dispatch_policies.register("micro_batch", _micro_batch_policy)
    return registry


def _telegram_publisher(config: ProductionConfig, http: aiohttp.ClientSession) -> ReportPublisher:
    telegram = config.providers.telegram
    resilience = config.resilience
    return TelegramReportPublisher(
        telegram,
        http=http,
        max_attempts=resilience.delivery_max_attempts,
        retry_delay_seconds=resilience.delivery_retry_delay_seconds,
    )


def _telegram_source(config: ProductionConfig) -> TelegramMessageSource:
    return TelegramMessageSource(config.providers.telegram)


def _codex_analyzer(config: ProductionConfig) -> Analyzer:
    return CodexAnalysisAdapter(config)


def _filesystem_repositories(state_dir: Path) -> StateRepositories:
    return FilesystemRepositories(
        FilesystemCheckpointRepository(state_dir),
        FilesystemRunManifestRepository(state_dir),
    )


def _filesystem_report_store(report_dir: Path, retention_days: int) -> ReportStore:
    return FilesystemReportAdapter(report_dir, retention_days=retention_days)


def _micro_batch_policy(config: ProductionConfig) -> MicroBatchDispatchPolicy:
    return MicroBatchDispatchPolicy(
        timedelta(minutes=config.service.realtime.micro_batch_interval_minutes)
    )


__all__ = ["FilesystemRepositories", "create_builtin_registry"]
