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
from mti_digest.adapters.state.filesystem import FilesystemCheckpointStore
from mti_digest.application.ports import ReportStore, RunManifestStore
from mti_digest.composition.registry import CheckpointRepository, ComponentRegistry, Repositories
from mti_digest.configuration.models import ProductionConfig
from mti_digest.domain.models import Checkpoint, RunManifest
from mti_digest.runtime.dispatch import ImmediateDispatchPolicy, MicroBatchDispatchPolicy


@dataclass(frozen=True, slots=True)
class FilesystemRepositories:
    checkpoints: CheckpointRepository
    manifests: RunManifestStore
    reports: ReportStore


@dataclass(frozen=True, slots=True)
class FilesystemCheckpointRepository:
    """Translate the durable filesystem state shape to application ports."""

    store: FilesystemCheckpointStore

    @property
    def state_dir(self) -> Path:
        return self.store.state_dir

    def load(self) -> Checkpoint | None:
        state = self.store.load()
        return None if state is None else Checkpoint(state.last_processed_message_id)

    def load_required(self) -> Checkpoint:
        return self.store.load_required()

    def bootstrap(self, latest_id: int) -> Checkpoint:
        return self.store.bootstrap(latest_id)

    def commit(self, checkpoint: Checkpoint) -> Checkpoint:
        return self.store.commit(checkpoint)

    def rebase(self, checkpoint: Checkpoint) -> Checkpoint:
        return self.store.rebase(checkpoint)

    def write_manifest(self, manifest: RunManifest) -> None:
        self.store.write_manifest(manifest)


def create_builtin_registry() -> ComponentRegistry:
    """Create a fresh registry; it is safe to customize per application instance."""
    registry = ComponentRegistry()
    registry.sources.register(
        "telegram", lambda config: TelegramMessageSource(config.providers.telegram)
    )
    registry.analyzers.register("codex", CodexAnalysisAdapter)
    registry.renderers.register("markdown", lambda _config: MarkdownReportAdapter())
    registry.publishers.register("telegram", _telegram_publisher)
    registry.repositories.register("filesystem", _filesystem_repositories)
    registry.dispatch_policies.register("immediate", lambda _config: ImmediateDispatchPolicy())
    registry.dispatch_policies.register("micro_batch", _micro_batch_policy)
    return registry


def _telegram_publisher(
    config: ProductionConfig, http: aiohttp.ClientSession
) -> TelegramReportPublisher:
    telegram = config.providers.telegram
    resilience = config.resilience
    return TelegramReportPublisher(
        telegram,
        http=http,
        max_attempts=resilience.delivery_max_attempts,
        retry_delay_seconds=resilience.delivery_retry_delay_seconds,
    )


def _filesystem_repositories(state_dir: Path, report_dir: Path) -> Repositories:
    store = FilesystemCheckpointRepository(FilesystemCheckpointStore(state_dir))
    return FilesystemRepositories(store, store, FilesystemReportAdapter(report_dir))


def _micro_batch_policy(config: ProductionConfig) -> MicroBatchDispatchPolicy:
    return MicroBatchDispatchPolicy(
        timedelta(minutes=config.service.realtime.micro_batch_interval_minutes)
    )


__all__ = ["FilesystemRepositories", "create_builtin_registry"]
