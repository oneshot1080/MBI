"""Immutable production application assembled from typed configuration and ports."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

import aiohttp

from mti_digest.adapters.state.checkpoint import FilesystemRunLock
from mti_digest.application.incident_ports import OperationalStore
from mti_digest.application.incidents import IncidentResolver
from mti_digest.application.ports import (
    Analyzer,
    MaintenanceMessageSource,
    ReportRenderer,
    RunLock,
)
from mti_digest.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mti_digest.application.stages import chunk_messages
from mti_digest.composition.builtins import create_builtin_registry
from mti_digest.composition.registry import (
    ComponentRegistry,
    OperationalStateRepositories,
    PublisherBuilder,
    ReportStoreBuilder,
    StateRepositories,
)
from mti_digest.configuration.loader import load_production_config
from mti_digest.configuration.models import ProductionConfig
from mti_digest.configuration.profiles import (
    get_profile,
    resolve_profile_config_path,
)
from mti_digest.domain.models import (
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
from mti_digest.domain.profile import ChannelProfile
from mti_digest.errors import ConfigError, StateError
from mti_digest.runtime.dispatch import DispatchPolicy
from mti_digest.runtime.realtime import RealtimeRuntime


@dataclass(frozen=True, slots=True)
class Application:
    """The configured service API; callers never select concrete adapters."""

    config: ProductionConfig
    _source: MaintenanceMessageSource
    _analyzer: Analyzer
    _renderer: ReportRenderer
    _repositories: StateRepositories
    _publisher_builder: PublisherBuilder
    _report_store_builder: ReportStoreBuilder
    _dispatch_policy_builder: Callable[[ProductionConfig], DispatchPolicy]
    _state_dir: Path
    _operational_store: OperationalStore | None = None
    _profile: ChannelProfile | None = None

    @property
    def profile(self) -> ChannelProfile | None:
        """The associated channel profile, if built from or bound to one."""
        return self._profile

    @property
    def profile_id(self) -> str:
        """The profile ID string, defaulting to 'mti'."""
        return self._profile.id if self._profile is not None else "mti"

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
            return await RunDigest().execute(request, dependencies)

    async def realtime(self, *, report_dir: Path | None = None) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            request, dependencies = self._run_configuration(http, False, report_dir)
            await RealtimeRuntime(
                self._source,
                RunDigest(),
                request,
                dependencies,
                self._dispatch_policy_builder(self.config),
            ).run()

    async def probe(self) -> None:
        name = self._profile.name if self._profile else "MBI"
        file_prefix = self.profile_id if self._profile else "mbi"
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
            await self._publisher_builder(self.config, http).publish(report, path)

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
        name = self._profile.name if self._profile else "MBI"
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
            incident_mode=self.config.incidents.mode,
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
            publisher=self._publisher_builder(self.config, http),
            clock=lambda: datetime.now(UTC),
            outbox=operational_store.outbox if operational_store is not None else None,
            operational_store=operational_store,
            incident_resolver=(
                IncidentResolver(self.config.incidents) if operational_store is not None else None
            ),
        )
        return request, dependencies


class ApplicationFactory:
    """Build one immutable application from a config and extension registry."""

    def __init__(self, registry: ComponentRegistry, state_dir: Path) -> None:
        self._registry = registry
        self._state_dir = state_dir

    def create(
        self,
        config: ProductionConfig,
        profile: ChannelProfile | None = None,
    ) -> Application:
        repositories = self._registry.state_stores.resolve(config.components.state_store)(
            self._state_dir
        )
        operational_store = (
            repositories.operational_store
            if isinstance(repositories, OperationalStateRepositories)
            else None
        )
        return Application(
            config=config,
            _source=self._registry.sources.resolve(config.components.source)(config),
            _analyzer=self._registry.analyzers.resolve(config.components.analyzer)(config),
            _renderer=self._registry.renderers.resolve(config.components.renderer)(config),
            _repositories=repositories,
            _operational_store=operational_store,
            _publisher_builder=self._registry.publishers.resolve(config.components.publisher),
            _report_store_builder=self._registry.report_stores.resolve(
                config.components.report_store
            ),
            _dispatch_policy_builder=self._registry.dispatch_policies.resolve(
                config.service.realtime.dispatch_policy
            ),
            _state_dir=self._state_dir,
            _profile=profile,
        )


def build_application(
    config_path: Path,
    environ: Mapping[str, str],
    *,
    state_dir: Path | None = None,
    registry: ComponentRegistry | None = None,
    profile: ChannelProfile | None = None,
) -> Application:
    """Load one bundle and assemble its graph through an explicitly-owned registry."""
    config = load_production_config(config_path, environ)
    return ApplicationFactory(
        registry or create_builtin_registry(),
        state_dir if state_dir is not None else config.runtime.state_directory,
    ).create(config, profile=profile)


def build_profile_application(
    profile_id: str,
    environ: Mapping[str, str],
    *,
    config_root: Path | None = None,
    storage_path: Path | None = None,
    state_dir: Path | None = None,
    registry: ComponentRegistry | None = None,
    base_dir: Path | None = None,
) -> Application:
    """Resolve a ChannelProfile by ID, load its config bundle, and assemble the application."""
    root = config_root if config_root is not None else base_dir
    profile = get_profile(profile_id, storage_path)
    if profile is None:
        raise ConfigError(f"unknown channel profile: {profile_id}")
    config_path = resolve_profile_config_path(profile, root)
    if state_dir is not None:
        resolved_state_dir = state_dir
    elif "MBI_STATE_DIR" in environ:
        base_state = Path(environ["MBI_STATE_DIR"])
        resolved_state_dir = base_state / profile.id if profile.id != "mti" else base_state
    elif "MTI_STATE_DIR" in environ:
        base_state = Path(environ["MTI_STATE_DIR"])
        resolved_state_dir = base_state / profile.id if profile.id != "mti" else base_state
    else:
        resolved_state_dir = None
    return build_application(
        config_path,
        environ,
        state_dir=resolved_state_dir,
        registry=registry,
        profile=profile,
    )


def _analysis_policy(
    config: ProductionConfig, profile: ChannelProfile | None = None
) -> AnalysisPolicy:
    prompts: dict[str, str] = {}
    if profile is not None:
        if profile.extract_prompt:
            prompts["extract"] = profile.extract_prompt
        if profile.synthesize_prompt:
            prompts["synthesize"] = profile.synthesize_prompt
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
        prompts=MappingProxyType(prompts),
    )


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
