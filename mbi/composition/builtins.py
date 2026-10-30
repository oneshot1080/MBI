"""The sole registration site for production adapter implementations."""

from __future__ import annotations

import tarfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import aiohttp

from mbi.adapters.analysis.agy import AgyAnalysisAdapter
from mbi.adapters.analysis.codex import CodexAnalysisAdapter
from mbi.adapters.analysis.opencode import OpencodeAnalysisAdapter
from mbi.adapters.publishing.telegram import TelegramReportPublisher
from mbi.adapters.report.filesystem import FilesystemReportAdapter
from mbi.adapters.report.markdown import MarkdownReportAdapter
from mbi.adapters.source.telegram import TelegramMessageSource
from mbi.adapters.state.checkpoint import (
    FilesystemCheckpointRepository,
)
from mbi.adapters.state.manifest import FilesystemRunManifestRepository
from mbi.adapters.state.sqlite_migration import (
    MigrationResult,
    migrate_filesystem_state,
)
from mbi.adapters.state.sqlite_store import (
    SQLiteCheckpointRepository,
    SQLiteIncidentAuditReader,
    SQLiteOperationalStore,
    SQLiteRunRepository,
)
from mbi.application.incident_ports import IncidentAuditReader, OperationalStore
from mbi.application.ports import (
    Analyzer,
    ReportPublisher,
    ReportStore,
    RunManifestStore,
)
from mbi.composition.registry import (
    CheckpointRepository,
    ComponentRegistry,
    StateRepositories,
)
from mbi.configuration.models import ResilienceSettings, ServiceSettings, TelegramProviderConfig
from mbi.domain.models import Checkpoint, JsonValue, RunManifest
from mbi.errors import ConfigError, StateError
from mbi.runtime.dispatch import (
    ImmediateDispatchPolicy,
    MicroBatchDispatchPolicy,
)


@dataclass(frozen=True, slots=True)
class FilesystemRepositories:
    checkpoints: CheckpointRepository
    manifests: RunManifestStore


@dataclass(frozen=True, slots=True)
class SqliteRepositories:
    checkpoints: SqliteCheckpointStore
    manifests: SqliteRunManifestStore
    operational_store: OperationalStore


def create_builtin_registry() -> ComponentRegistry:
    """Create a fresh registry; it is safe to customize per application instance."""
    registry = ComponentRegistry()
    registry.sources.register("telegram", _telegram_source)
    registry.analyzers.register("codex", _codex_analyzer)
    registry.analyzers.register("opencode", _opencode_analyzer)
    registry.analyzers.register("agy", _agy_analyzer)
    registry.renderers.register("markdown", MarkdownReportAdapter)
    registry.publishers.register("telegram", _telegram_publisher)
    registry.state_stores.register("filesystem", _filesystem_repositories)
    registry.state_stores.register("sqlite", _sqlite_repositories)
    registry.report_stores.register("filesystem", _filesystem_report_store)
    registry.dispatch_policies.register("immediate", lambda _service: ImmediateDispatchPolicy())
    registry.dispatch_policies.register("micro_batch", _micro_batch_policy)
    return registry


def _telegram_publisher(
    settings: Mapping[str, JsonValue],
    resilience: ResilienceSettings,
    http: aiohttp.ClientSession,
) -> ReportPublisher:
    telegram = _telegram_settings(settings)
    return TelegramReportPublisher(
        telegram,
        http=http,
        max_attempts=resilience.delivery_max_attempts,
        retry_delay_seconds=resilience.delivery_retry_delay_seconds,
    )


def _telegram_source(settings: Mapping[str, JsonValue]) -> TelegramMessageSource:
    return TelegramMessageSource(_telegram_settings(settings))


def _codex_analyzer(
    settings: Mapping[str, JsonValue], resilience: ResilienceSettings, work_directory: Path
) -> Analyzer:
    return CodexAnalysisAdapter(settings, resilience, work_directory)


def _opencode_analyzer(
    settings: Mapping[str, JsonValue], resilience: ResilienceSettings, work_directory: Path
) -> Analyzer:
    return OpencodeAnalysisAdapter(settings, resilience, work_directory)


def _agy_analyzer(
    settings: Mapping[str, JsonValue], resilience: ResilienceSettings, work_directory: Path
) -> Analyzer:
    return AgyAnalysisAdapter(settings, resilience, work_directory)


def _telegram_settings(settings: Mapping[str, JsonValue]) -> TelegramProviderConfig:
    try:
        return TelegramProviderConfig(
            api_id=int(str(settings["api_id"])),
            api_hash=str(settings["api_hash"]),
            session=Path(str(settings["session"])),
            source_channel=str(settings["source_channel"]),
            bot_token=str(settings["bot_token"]),
            destination_chat=int(str(settings["destination_chat"])),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ConfigError("invalid telegram provider settings") from error


def _filesystem_repositories(state_dir: Path) -> StateRepositories:
    return FilesystemRepositories(
        FilesystemCheckpointRepository(state_dir),
        FilesystemRunManifestRepository(state_dir),
    )


class SqliteCheckpointStore:
    """Checkpoint capabilities backed by the SQLite operational store."""

    def __init__(self, checkpoints: SQLiteCheckpointRepository) -> None:
        self._checkpoints = checkpoints

    def load(self) -> Checkpoint | None:
        return self._checkpoints.load()

    def load_required(self) -> Checkpoint:
        return self._checkpoints.load_required()

    def bootstrap(self, latest_id: int) -> Checkpoint:
        if self.load() is not None:
            raise StateError("state already initialized")
        checkpoint = Checkpoint(latest_id)
        self._checkpoints.put(checkpoint)
        return checkpoint

    def commit(self, checkpoint: Checkpoint) -> Checkpoint:
        current = self.load_required()
        if checkpoint.last_processed_message_id < current.last_processed_message_id:
            raise StateError("checkpoint cannot move backwards")
        self._checkpoints.put(checkpoint)
        return checkpoint

    def rebase(self, checkpoint: Checkpoint) -> Checkpoint:
        if checkpoint.last_processed_message_id < 0:
            raise StateError("checkpoint must be non-negative")
        self.load_required()
        self._checkpoints.put(checkpoint)
        return checkpoint


class SqliteRunManifestStore:
    """Run-manifest write capability backed by the SQLite operational store."""

    def __init__(self, runs: SQLiteRunRepository) -> None:
        self._runs = runs

    def write_manifest(self, manifest: RunManifest) -> None:
        self._runs.put(manifest)


def _sqlite_repositories(state_dir: Path) -> StateRepositories:
    target_path = (
        state_dir if state_dir.suffix in {".sqlite", ".db"} else state_dir / "state.sqlite"
    )
    store = SQLiteOperationalStore(target_path)
    store.initialize()
    return SqliteRepositories(
        checkpoints=SqliteCheckpointStore(store.checkpoints),
        manifests=SqliteRunManifestStore(store.runs),
        operational_store=store,
    )


def run_state_migration(source: Path, backup: Path, output: Path) -> MigrationResult:
    """Verify the operator's backup archive, then run the validated import."""
    _require_readable_backup(backup)
    return migrate_filesystem_state(source, output)


def open_audit_reader(database: Path) -> IncidentAuditReader:
    """Composition-owned factory for the read-only incident audit surface.

    The CLI injects this via ``CliDependencies.open_audit_reader`` instead of
    lazy-loading the adapter with ``importlib``.
    """
    reader = SQLiteIncidentAuditReader(database)
    assert isinstance(reader, IncidentAuditReader)
    return reader


def _require_readable_backup(backup: Path) -> None:
    try:
        with tarfile.open(backup, "r:gz") as archive:
            archive.getmembers()
    except (tarfile.TarError, OSError) as error:
        raise StateError(f"backup archive {backup} is not a readable tar.gz archive") from error


def _filesystem_report_store(report_dir: Path, retention_days: int) -> ReportStore:
    return FilesystemReportAdapter(report_dir, retention_days=retention_days)


def _micro_batch_policy(service: ServiceSettings) -> MicroBatchDispatchPolicy:
    return MicroBatchDispatchPolicy(
        timedelta(minutes=service.realtime.micro_batch_interval_minutes),
        max_messages=service.realtime.micro_batch_max_messages,
    )


__all__ = [
    "FilesystemRepositories",
    "SqliteCheckpointStore",
    "SqliteRepositories",
    "SqliteRunManifestStore",
    "create_builtin_registry",
    "open_audit_reader",
    "run_state_migration",
]
