"""The sole registration site for production adapter implementations."""

from __future__ import annotations

import tarfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

import aiohttp

from mbi.adapters.analysis.agy import AgyAnalysisAdapter, AgyCliAnalyzer
from mbi.adapters.analysis.codex import (
    CodexAnalysisAdapter,
    CodexCliAnalyzer,
    RetryingAnalysisBackend,
)
from mbi.adapters.analysis.commandcode import (
    CommandCodeAnalysisAdapter,
    CommandCodeAnalysisBackend,
    load_commandcode_config,
)
from mbi.adapters.analysis.fallback import (
    FallbackAnalysisAdapter,
    FallbackAnalysisBackend,
)
from mbi.adapters.analysis.opencode import (
    OpencodeAnalysisAdapter,
    OpencodeCliAnalyzer,
)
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
from mbi.application.analysis_pipeline import AnalysisBackend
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
    AdaptiveDebounceDispatchPolicy,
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
    registry.analyzers.register("commandcode", _commandcode_analyzer)
    registry.analyzers.register("fallback", _fallback_analyzer)
    registry.analyzers.register("composite", _fallback_analyzer)
    registry.renderers.register("markdown", MarkdownReportAdapter)
    registry.publishers.register("telegram", _telegram_publisher)
    registry.state_stores.register("filesystem", _filesystem_repositories)
    registry.state_stores.register("sqlite", _sqlite_repositories)
    registry.report_stores.register("filesystem", _filesystem_report_store)
    registry.dispatch_policies.register("immediate", lambda _service: ImmediateDispatchPolicy())
    registry.dispatch_policies.register("micro_batch", _micro_batch_policy)
    registry.dispatch_policies.register("adaptive_debounce", _adaptive_debounce_policy)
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


def _commandcode_analyzer(
    settings: Mapping[str, JsonValue], resilience: ResilienceSettings, work_directory: Path
) -> Analyzer:
    return CommandCodeAnalysisAdapter(settings, resilience, work_directory)



AnalysisBackendFactory = Callable[
    [Mapping[str, JsonValue], ResilienceSettings, Path], AnalysisBackend
]


class AnalysisBackendRegistry:
    """Pluggable registry for analysis backends used in fallback chains and composition pipelines."""

    def __init__(self) -> None:
        self._builders: dict[str, AnalysisBackendFactory] = {}

    def register(self, name: str, builder: AnalysisBackendFactory) -> None:
        self._builders[name.lower()] = builder

    def resolve(
        self,
        name: str,
        settings: Mapping[str, JsonValue],
        resilience: ResilienceSettings,
        work_directory: Path,
    ) -> AnalysisBackend:
        builder = self._builders.get(name.lower())
        if not builder:
            supported = ", ".join(sorted(self._builders.keys()))
            raise ConfigError(
                f"unsupported analysis provider: {name!r}. Supported providers: [{supported}]"
            )
        return builder(settings, resilience, work_directory)

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._builders.keys()))


def create_builtin_backend_registry() -> AnalysisBackendRegistry:
    registry = AnalysisBackendRegistry()
    registry.register(
        "agy",
        lambda s, r, _: RetryingAnalysisBackend(AgyCliAnalyzer(s, r), r.codex_max_attempts, label="Agy"),
    )
    registry.register(
        "codex",
        lambda s, r, _: RetryingAnalysisBackend(CodexCliAnalyzer(s, r), r.codex_max_attempts, label="Codex"),
    )
    registry.register(
        "commandcode",
        lambda s, _, w: CommandCodeAnalysisBackend(load_commandcode_config(settings=s)),
    )
    registry.register(
        "opencode",
        lambda s, r, _: RetryingAnalysisBackend(
            OpencodeCliAnalyzer({"binary": s.get("binary", "opencode"), **s}, r),
            r.codex_max_attempts,
            label="OpenCode",
        ),
    )
    return registry


_GLOBAL_BACKEND_REGISTRY = create_builtin_backend_registry()


def get_backend_registry() -> AnalysisBackendRegistry:
    """Return the global registry of pluggable analysis backends."""
    return _GLOBAL_BACKEND_REGISTRY


def register_analysis_backend(name: str, builder: AnalysisBackendFactory) -> None:
    """Plug in a custom analysis backend implementation dynamically."""
    _GLOBAL_BACKEND_REGISTRY.register(name, builder)


def resolve_analyzer_metadata(
    vendor: str, providers_data: Mapping[str, Any] | None = None
) -> dict[str, str]:
    """Polymorphically resolve analyzer vendor, model name, and binary path without hardcoded branching."""
    providers = providers_data if isinstance(providers_data, Mapping) else {}
    vendor_key = str(vendor).strip().lower()
    vendor_cfg = providers.get(vendor_key, {})
    if not isinstance(vendor_cfg, Mapping):
        vendor_cfg = {}

    model = str(vendor_cfg.get("model") or "").strip()
    binary = str(vendor_cfg.get("binary") or "").strip()

    # Dynamic provider descriptor defaults
    descriptors: dict[str, tuple[str, str]] = {
        "commandcode": ("Command Code CLI", "cmdc"),
        "codex": ("Codex CLI", "codex"),
        "agy": ("Agy CLI", "agy"),
        "opencode": ("OpenCode CLI", "opencode"),
        "fallback": ("Fallback Chain", ""),
        "composite": ("Composite Analyzer", ""),
    }

    default_model, default_binary = descriptors.get(vendor_key, (vendor_key, ""))
    final_model = model or default_model
    final_binary = binary or default_binary

    return {
        "vendor": vendor_key,
        "model": final_model,
        "binary": final_binary,
    }


def _fallback_analyzer(
    settings: Mapping[str, JsonValue], resilience: ResilienceSettings, work_directory: Path
) -> Analyzer:
    backend_reg = get_backend_registry()
    default_chain = tuple(name for name in backend_reg.names() if name != "fallback")
    raw_chain = settings.get("chain", default_chain)
    if isinstance(raw_chain, (list, tuple)):
        chain = [str(x) for x in raw_chain]
    else:
        chain = list(default_chain)

    strategy = str(settings.get("strategy", "priority"))

    all_providers = settings.get("_all_providers")
    if not isinstance(all_providers, Mapping):
        all_providers = {}

    backends: list[tuple[str, AnalysisBackend]] = []
    for provider_name in chain:
        provider_settings = all_providers.get(provider_name, {})
        if not isinstance(provider_settings, Mapping):
            provider_settings = {}

        backend = backend_reg.resolve(
            provider_name, provider_settings, resilience, work_directory
        )
        backends.append((provider_name, backend))

    fallback_backend = FallbackAnalysisBackend(backends, strategy=strategy)
    return FallbackAnalysisAdapter(fallback_backend)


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
    if not isinstance(reader, IncidentAuditReader):
        raise TypeError("Expected IncidentAuditReader instance")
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


def _adaptive_debounce_policy(service: ServiceSettings) -> AdaptiveDebounceDispatchPolicy:
    debounce = getattr(service.realtime, "debounce_seconds", 20.0)
    max_debounce = getattr(service.realtime, "max_debounce_seconds", 60.0)
    max_messages = service.realtime.micro_batch_max_messages or 30
    return AdaptiveDebounceDispatchPolicy(
        debounce_seconds=debounce,
        max_debounce_seconds=max_debounce,
        max_messages=max_messages,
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
