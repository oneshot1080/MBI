"""Immutable production application assembled from typed configuration and ports."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType

import aiohttp

from mbi.adapters.enrichment.cve_enricher import CachedThreatIntelEnricher
from mbi.adapters.publishing.auto_report import AutoReportService
from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
from mbi.adapters.state.checkpoint import FilesystemRunLock
from mbi.application.incident_ports import OperationalStore
from mbi.application.incidents import IncidentResolver
from mbi.application.ports import (
    Analyzer,
    MaintenanceMessageSource,
    ReportPublisher,
    ReportRenderer,
    RunLock,
)
from mbi.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mbi.application.stages import chunk_messages
from mbi.composition.builtins import create_builtin_registry
from mbi.composition.registry import (
    ComponentRegistry,
    OperationalStateRepositories,
    ReportStoreBuilder,
    StateRepositories,
)
from mbi.configuration.loader import load_profile_config
from mbi.configuration.models import ProfileConfig, ServiceSettings
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisRule,
    BatchWindow,
    Checkpoint,
    JsonValue,
    Message,
    RenderedReport,
    ReportContext,
    RunOutcome,
)
from mbi.domain.profile import ProfileMetadata
from mbi.errors import ConfigError, StateError
from mbi.runtime.dispatch import DispatchPolicy
from mbi.runtime.realtime import RealtimeRuntime


@dataclass(frozen=True, slots=True)
class Application:
    """The configured service API; callers never select concrete adapters."""

    config: ProfileConfig
    _source: MaintenanceMessageSource
    _analyzer: Analyzer
    _renderer: ReportRenderer
    _repositories: StateRepositories
    _publisher_builder: Callable[[aiohttp.ClientSession], ReportPublisher]
    _report_store_builder: ReportStoreBuilder
    _dispatch_policy_builder: Callable[[ServiceSettings], DispatchPolicy]
    _state_dir: Path
    _profile: ProfileMetadata
    _operational_store: OperationalStore | None = None
    _policy_loader: Callable[[int], AnalysisPolicy] | None = None

    @property
    def profile(self) -> ProfileMetadata:
        """The explicit profile associated with this application."""
        return self._profile

    @property
    def profile_id(self) -> str:
        """The explicit profile ID."""
        return self._profile.id

    async def bootstrap(self) -> Checkpoint:
        existing = self._repositories.checkpoints.load()
        if existing is not None:
            return existing
        return self._repositories.checkpoints.bootstrap(await self._source.latest_message_id())

    def current_checkpoint(self) -> Checkpoint:
        return self._repositories.checkpoints.load_required()

    async def unread_messages(self) -> tuple[Message, ...]:
        return await self._source.fetch_unread()

    async def run(self, *, dry_run: bool = False, report_dir: Path | None = None) -> RunOutcome:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            request, dependencies = self._run_configuration(http, dry_run, report_dir)
            try:
                return await RunDigest().execute(request, dependencies)
            finally:
                if dependencies.auto_report is not None:
                    await dependencies.auto_report.drain(timeout_seconds=180.0)

    async def realtime(
        self,
        *,
        report_dir: Path | None = None,
        status_callback: Callable[[str, str | None], None] | None = None,
    ) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            request, dependencies = self._run_configuration(http, False, report_dir)
            dispatch = self._dispatch_policy_builder(self.config.service)
            if hasattr(dispatch, "on_idle_wake") and hasattr(self._analyzer, "warm"):
                policy = _analysis_policy(self.config, self.profile)
                dispatch.on_idle_wake = lambda: self._analyzer.warm(policy)
                asyncio.create_task(self._analyzer.warm(policy))
            try:
                await RealtimeRuntime(
                    self._source,
                    RunDigest(),
                    request,
                    dependencies,
                    dispatch,
                    catch_up_page_messages=self.config.resilience.catch_up_page_messages,
                    max_catch_up_messages=self.config.resilience.max_catch_up_messages,
                    status_callback=status_callback,
                ).run()
            finally:
                if dependencies.auto_report is not None:
                    await dependencies.auto_report.drain(timeout_seconds=30.0)

    async def probe(self) -> None:
        name = self._profile.name
        file_prefix = self.profile_id
        report = RenderedReport(
            summary=f"{name} delivery probe: summary and attachment transport check.",
            markdown=f"# {name} Delivery Probe\n\nThis message does not process source content.\n",
            filename=f"{file_prefix}-delivery-probe.md",
            run_id="probe",
        )
        path = self._report_store_builder(
            self.config.runtime.report_directory, self.config.retention.report_days
        ).write(report)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            await self._publisher_builder(http).publish(report, path)

    def rebase(self, last_processed_message_id: int) -> Checkpoint:
        """Explicitly move the durable checkpoint for maintenance tooling."""
        return self._repositories.checkpoints.rebase(Checkpoint(last_processed_message_id))

    async def rebase_recent(self, limit: int) -> tuple[int, int, int]:
        """Atomically rewind to a bounded recent source window for replay tooling."""
        if limit < 1:
            raise StateError("recent replay limit must be positive")
        with _run_lock(self._state_dir / "run.lock"):
            messages = await self._source.fetch_recent(limit)
            if not messages:
                raise StateError("cannot rebase from an empty source channel")
            checkpoint = min(message.id for message in messages) - 1
            previous = self.current_checkpoint().last_processed_message_id
            if checkpoint >= previous:
                raise StateError("recent source window does not require a backward rebase")
            self.rebase(checkpoint)
            return previous, checkpoint, len(messages)

    async def reset_checkpoint_to_latest(self) -> tuple[int, int]:
        """Atomically advance or reset the checkpoint to the newest message in the channel."""
        with _run_lock(self._state_dir / "run.lock"):
            latest_id = await self._source.latest_message_id()
            if latest_id <= 0:
                raise StateError("cannot reset checkpoint from an empty source channel")
            existing = self._repositories.checkpoints.load()
            previous = 0 if existing is None else existing.last_processed_message_id
            if existing is None:
                self._repositories.checkpoints.bootstrap(latest_id)
            else:
                self.rebase(latest_id)
            return previous, latest_id

    async def analyze_recent(self, limit: int, output_path: Path) -> int:
        """Analyze a bounded source sample without delivery or checkpoint mutation."""
        if limit < 1:
            raise StateError("recent sample limit must be positive")
        messages = await self._source.fetch_recent(limit)
        name = self._profile.name
        if not messages:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                f"# {name} recent sample\n\nRead: 0 messages\n", encoding="utf-8"
            )
            return 0
        policy = _analysis_policy(self.config, self.profile)
        run_dir = output_path.parent / ".runs" / "recent-sample"
        chunks = chunk_messages(
            messages, self.config.pipeline.messages_per_batch, self.config.pipeline.max_characters
        )
        extracted = await asyncio.gather(
            *(
                self._analyzer.extract(chunk, policy, run_dir / f"extract-{index:04d}")
                for index, chunk in enumerate(chunks)
            )
        )
        analysis = await self._analyzer.synthesize(
            tuple(extracted),
            policy,
            frozenset(message.id for message in messages),
            run_dir / "synthesize",
            source_links={message.id: message.url for message in messages},
        )
        report = self._renderer.render(
            analysis,
            ReportContext(
                tuple(message.id for message in messages),
                analysis.excluded_message_ids,
                datetime.now(UTC),
                self.config.service.timezone,
                self.config.bundle_hash,
                "recent-sample",
                "recent-sample",
                MappingProxyType(dict(self.config.rules.priorities)),
                read_ids=tuple(message.id for message in messages),
            ),
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(report.markdown, encoding="utf-8")
        return len(messages)

    def _run_configuration(
        self,
        http: aiohttp.ClientSession,
        dry_run: bool,
        report_dir: Path | None,
    ) -> tuple[RunDigestRequest, RunDigestDependencies]:
        directory = report_dir or self.config.runtime.report_directory
        request = RunDigestRequest(
            policy=_analysis_policy(self.config, self.profile),
            batch=BatchWindow(
                self.config.pipeline.messages_per_batch, self.config.pipeline.max_characters
            ),
            timezone=self.config.service.timezone,
            report_dir=directory,
            lock_path=self._state_dir / "run.lock",
            retention_days=self.config.retention.report_days,
            dry_run=dry_run,
            emit_batch_report=self.config.pipeline.emit_batch_report,
            incident_mode=self.config.incidents.mode,
            policy_loader=self._policy_loader,
            analysis_max_parallel_chunks=self.config.resilience.analysis_max_parallel_chunks,
            profile_id=self.profile_id,
            preprocessor=self.config.pipeline.preprocessor,
            dedup_window_hours=self.config.pipeline.dedup_window_hours,
            dedup_similarity_threshold=self.config.pipeline.dedup_similarity_threshold,
            negative_sample_rate=self.config.pipeline.negative_sample_rate,
        )
        operational_store = self._operational_store
        dependencies = RunDigestDependencies(
            source=self._source,
            checkpoints=self._repositories.checkpoints,
            manifests=self._repositories.manifests,
            lock_factory=_run_lock,
            analyzer=self._analyzer,
            renderer=self._renderer,
            reports=self._report_store_builder(directory, self.config.retention.report_days),
            publisher=self._publisher_builder(http),
            clock=lambda: datetime.now(UTC),
            outbox=operational_store.outbox if operational_store is not None else None,
            operational_store=operational_store,
            incident_resolver=(
                IncidentResolver(
                    self.config.incidents,
                    {rule.id: rule.dedup for rule in self.config.rules.rules},
                    self.config.bundle_hash,
                    frozenset(
                        rule.id for rule in self.config.rules.rules
                        if rule.attention == "focus" and rule.exclusive
                    ),
                ) if operational_store is not None else None
            ),
            enricher=CachedThreatIntelEnricher(
                http=http,
                cache_dir=self._state_dir / "intel-cache",
            ),
            auto_report=self._build_auto_report_service(operational_store, directory, dry_run),
        )
        return request, dependencies

    def _build_auto_report_service(
        self,
        operational_store: OperationalStore | None,
        report_dir: Path,
        dry_run: bool,
    ) -> AutoReportService | None:
        if dry_run or not self.config.auto_report.enabled or operational_store is None:
            return None
        tracker = getattr(operational_store, "alerts", None)
        if not isinstance(tracker, SQLiteAlertTracker):
            return None
        return AutoReportService(
            config=self.config.auto_report,
            profile_id=self.profile_id,
            timezone=self.config.service.timezone,
            report_dir=report_dir,
            tracker=tracker,
            publisher_builder=self._publisher_builder,
        )


class ApplicationFactory:
    """Build one immutable application from a config and extension registry."""

    def __init__(self, registry: ComponentRegistry) -> None:
        self._registry = registry

    def create(
        self,
        profile: ProfileMetadata,
        config: ProfileConfig,
    ) -> Application:
        source_builder = self._registry.sources.resolve(config.components.source)
        analyzer_builder = self._registry.analyzers.resolve(config.components.analyzer)
        renderer_builder = self._registry.renderers.resolve(config.components.renderer)
        publisher_builder = self._registry.publishers.resolve(config.components.publisher)
        source_settings = _provider_settings(config, config.components.source)
        analyzer_settings = _provider_settings(config, config.components.analyzer)
        publisher_settings = _provider_settings(config, config.components.publisher)
        repositories = self._registry.state_stores.resolve(config.components.state_store)(
            config.runtime.database
        )
        operational_store = (
            repositories.operational_store
            if isinstance(repositories, OperationalStateRepositories)
            else None
        )
        return Application(
            config=config,
            _source=source_builder(source_settings),
            _analyzer=analyzer_builder(
                analyzer_settings, config.resilience, config.runtime.work_directory
            ),
            _renderer=renderer_builder(),
            _repositories=repositories,
            _operational_store=operational_store,
            _publisher_builder=lambda http: publisher_builder(
                publisher_settings, config.resilience, http
            ),
            _report_store_builder=self._registry.report_stores.resolve(
                config.components.report_store
            ),
            _dispatch_policy_builder=self._registry.dispatch_policies.resolve(
                config.service.realtime.dispatch_policy
            ),
            _state_dir=config.runtime.lock_directory,
            _profile=profile,
        )


def build_application(
    config_path: Path,
    environ: Mapping[str, str],
    *,
    state_dir: Path | None = None,
    registry: ComponentRegistry | None = None,
    profile: ProfileMetadata | None = None,
) -> Application:
    """Reject the removed implicit-profile composition path."""
    raise ConfigError("build_application was removed; use build_profile_application")


def build_profile_application(
    profile_id: str,
    environ: Mapping[str, str],
    *,
    config_root: Path | None = None,
    registry: ComponentRegistry | None = None,
) -> Application:
    """Load and compose exactly one explicitly selected profile."""
    config_root = config_root or Path(environ.get("MBI_CONFIG_ROOT", "config/profiles"))
    config = load_profile_config(config_root / profile_id, environ)
    application = ApplicationFactory(registry or create_builtin_registry()).create(config.metadata, config)
    return replace(
        application,
        _policy_loader=lambda _batch_index: _analysis_policy(
            load_profile_config(config_root / profile_id, environ), config.metadata
        ),
    )


def _analysis_policy(config: ProfileConfig, profile: ProfileMetadata) -> AnalysisPolicy:
    prompts = {
        "extract": f"config/profiles/{profile.id}/prompts/extract.md",
        "synthesize": f"config/profiles/{profile.id}/prompts/synthesize.md",
    }
    return AnalysisPolicy(
        rules_hash=sha256(f"analysis-policy-v2:{config.bundle_hash}".encode()).hexdigest(),
        rules=tuple(
            AnalysisRule(
                rule.id, rule.priority, rule.description, _json_mapping(rule.criteria),
                _json_mapping({
                    "enabled": rule.dedup.enabled,
                    "ttl_hours": rule.dedup.ttl_hours,
                    "secondary_ttl_hours": rule.dedup.secondary_ttl_hours,
                    "identity_fields": rule.dedup.identity_fields,
                    "identity_key_groups": rule.dedup.identity_key_groups,
                    "material_fact_types": rule.dedup.material_fact_types,
                    "authoritative_sources": rule.dedup.authoritative_sources,
                }),
                MappingProxyType(dict(rule.admission)),
                rule.attention,
                rule.exclusive,
                rule.category,
            )
            for rule in config.rules.rules
            if rule.enabled
        ),
        catalogs=_json_mapping(config.rules.catalogs),
        priorities=MappingProxyType(dict(config.rules.priorities)),
        evidence_policy=_json_mapping(config.rules.evidence_policy),
        prompts=MappingProxyType(prompts),
        schema_directory=f"config/profiles/{profile.id}/schemas",
    )


def _provider_settings(config: ProfileConfig, name: str) -> Mapping[str, JsonValue]:
    if name in {"fallback", "composite"} and name not in config.providers:
        return MappingProxyType({
            "chain": ("api",),
            "strategy": "priority",
            "_all_providers": config.providers,
        })
    try:
        raw_settings = config.providers[name]
        if name in {"fallback", "composite"}:
            settings = dict(raw_settings)
            settings["_all_providers"] = config.providers
            return MappingProxyType(settings)
        return raw_settings
    except KeyError as error:
        raise ConfigError(f"missing provider settings: {name}") from error


def _run_lock(path: Path) -> RunLock:
    return FilesystemRunLock(path)


def _json_mapping(values: Mapping[str, object]) -> Mapping[str, JsonValue]:
    return MappingProxyType({str(key): _json_value(value) for key, value in values.items()})


def _json_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (tuple, list)):
        return tuple(_json_value(item) for item in value)
    if isinstance(value, Mapping):
        return _json_mapping(value)
    raise ValueError(f"unsupported configured JSON value: {type(value).__name__}")


__all__ = ["Application", "ApplicationFactory", "build_application", "build_profile_application"]
