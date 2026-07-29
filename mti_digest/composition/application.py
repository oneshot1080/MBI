"""Immutable production application assembled from typed configuration and ports."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

import aiohttp

from mti_digest.adapters.state.checkpoint import FilesystemRunLock
from mti_digest.application.ports import (
    Analyzer,
    RealtimeMessageSource,
    ReportRenderer,
    ReportStore,
    RunLock,
    RunManifestStore,
)
from mti_digest.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mti_digest.composition.builtins import create_builtin_registry
from mti_digest.composition.registry import (
    CheckpointRepository,
    ComponentRegistry,
    PublisherBuilder,
    Repositories,
)
from mti_digest.configuration.loader import load_production_config
from mti_digest.configuration.models import ProductionConfig
from mti_digest.domain.models import (
    AnalysisPolicy,
    AnalysisRule,
    BatchWindow,
    Checkpoint,
    JsonValue,
    RenderedReport,
    RunOutcome,
)
from mti_digest.runtime.realtime import RealtimeRuntime


@dataclass(frozen=True, slots=True)
class Application:
    """The configured service API; callers never select concrete adapters."""

    config: ProductionConfig
    source: RealtimeMessageSource
    analyzer: Analyzer
    renderer: ReportRenderer
    checkpoints: CheckpointRepository
    manifests: RunManifestStore
    reports: ReportStore
    publisher_builder: PublisherBuilder
    repositories: Repositories
    registry: ComponentRegistry
    state_dir: Path

    async def bootstrap(self) -> Checkpoint:
        existing = self.checkpoints.load()
        if existing is not None:
            return existing
        return self.checkpoints.bootstrap(await self.source.latest_message_id())

    async def run(self, *, dry_run: bool = False, report_dir: Path | None = None) -> RunOutcome:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            request, dependencies = self._run_configuration(http, dry_run, report_dir)
            return await RunDigest().execute(request, dependencies)

    async def realtime(self, *, report_dir: Path | None = None) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            request, dependencies = self._run_configuration(http, False, report_dir)
            await RealtimeRuntime(
                self.source,
                RunDigest(),
                request,
                dependencies,
                self.registry.dispatch_policies.resolve(
                    self.config.service.realtime.dispatch_policy
                )(self.config),
            ).run()

    async def probe(self) -> None:
        report = RenderedReport(
            summary="MTI delivery probe: summary and attachment transport check.",
            markdown="# MTI Delivery Probe\n\nThis message does not process source content.\n",
            filename="mti-delivery-probe.md",
            run_id="probe",
        )
        path = self.repositories.reports.write(report)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            await self.publisher_builder(self.config, http).publish(report, path)

    def rebase(self, last_processed_message_id: int) -> Checkpoint:
        """Explicitly move the durable checkpoint for maintenance tooling."""
        return self.checkpoints.rebase(Checkpoint(last_processed_message_id))

    def _run_configuration(
        self,
        http: aiohttp.ClientSession,
        dry_run: bool,
        report_dir: Path | None,
    ) -> tuple[RunDigestRequest, RunDigestDependencies]:
        directory = report_dir or self.config.runtime.report_directory
        request = RunDigestRequest(
            policy=_analysis_policy(self.config),
            batch=BatchWindow(
                self.config.pipeline.messages_per_batch, self.config.pipeline.max_characters
            ),
            timezone=self.config.service.timezone,
            report_dir=directory,
            lock_path=self.state_dir / "run.lock",
            retention_days=self.config.retention.report_days,
            dry_run=dry_run,
        )
        dependencies = RunDigestDependencies(
            source=self.source,
            checkpoints=self.repositories.checkpoints,
            manifests=self.repositories.manifests,
            lock_factory=_run_lock,
            analyzer=self.analyzer,
            renderer=self.renderer,
            reports=self.repositories.reports,
            publisher=self.publisher_builder(self.config, http),
            clock=lambda: datetime.now(UTC),
        )
        return request, dependencies


class ApplicationFactory:
    """Build one immutable application from a config and extension registry."""

    def __init__(self, registry: ComponentRegistry, state_dir: Path) -> None:
        self._registry = registry
        self._state_dir = state_dir

    def create(self, config: ProductionConfig) -> Application:
        repositories = self._registry.repositories.resolve(config.components.state_store)(
            self._state_dir, config.runtime.report_directory
        )
        return Application(
            config=config,
            source=self._registry.sources.resolve(config.components.source)(config),
            analyzer=self._registry.analyzers.resolve(config.components.analyzer)(config),
            renderer=self._registry.renderers.resolve("markdown")(config),
            checkpoints=repositories.checkpoints,
            manifests=repositories.manifests,
            reports=repositories.reports,
            publisher_builder=self._registry.publishers.resolve(config.components.publisher),
            repositories=repositories,
            registry=self._registry,
            state_dir=self._state_dir,
        )


def build_application(
    config_path: Path,
    environ: Mapping[str, str],
    *,
    state_dir: Path,
    registry: ComponentRegistry | None = None,
) -> Application:
    """Load one bundle and assemble its graph through an explicitly-owned registry."""
    return ApplicationFactory(registry or create_builtin_registry(), state_dir).create(
        load_production_config(config_path, environ)
    )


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


__all__ = ["Application", "ApplicationFactory", "build_application"]
