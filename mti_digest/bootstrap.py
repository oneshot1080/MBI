"""Single composition root for the config-selected application graph."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
import os

import aiohttp

from mti_digest.application.run_coordinator import DigestRunCoordinator
from mti_digest.composition.factory import ApplicationComponents, ApplicationFactory, create_builtin_registry
from mti_digest.config import load_config
from mti_digest.configuration.loader import load_settings
from mti_digest.configuration.models import ApplicationSettings
from mti_digest.models import AppConfig
from mti_digest.pipeline import RunOutcome
from mti_digest.adapters.publishing.telegram import TelegramReportPublisher
from mti_digest.report import RenderedReport
from mti_digest.runtime.dispatch import ImmediateDispatchPolicy, MicroBatchDispatchPolicy
from mti_digest.runtime.realtime import RealtimeRuntime
from mti_digest.state import PipelineState, RunLock, StateStore


def _production_config_path() -> Path:
    configured = os.environ.get("MTI_CONFIG_PATH")
    if configured:
        return Path(configured)
    runtime = Path("/var/lib/mti-digest/runtime/config/production.toml")
    return runtime if runtime.exists() else Path("config/production.toml")


@dataclass(frozen=True, slots=True)
class Application:
    settings: ApplicationSettings
    config: AppConfig
    components: ApplicationComponents


def build_application(
    config_path: Path,
    environ: Mapping[str, str],
    *,
    state_dir: Path,
) -> Application:
    """Validate config once and construct the only concrete object graph."""
    settings = load_settings(config_path)
    config = load_config(config_path, environ)
    components = ApplicationFactory(create_builtin_registry(), state_dir).create(settings, config)
    return Application(settings, config, components)


async def bootstrap_triggered(config: AppConfig, *, state_dir: Path, report_dir: Path) -> PipelineState:
    application = build_application(_production_config_path(), os.environ, state_dir=state_dir)
    pipeline = ApplicationFactory(create_builtin_registry(), state_dir).create_bootstrap_pipeline(
        application.components, config, report_dir=report_dir,
    )
    return await pipeline.bootstrap()


async def run_triggered(
    config: AppConfig, *, state_dir: Path, report_dir: Path, dry_run: bool
) -> RunOutcome:
    application = build_application(_production_config_path(), os.environ, state_dir=state_dir)
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        factory = ApplicationFactory(create_builtin_registry(), state_dir)
        processor = factory.create_digest_processor(
            application.components, config, report_dir=report_dir, http=http,
        )
        result = await DigestRunCoordinator(
            application.components.source,
            application.components.checkpoint_store,
            application.components.checkpoint_store,
            processor,
            lock_factory=RunLock,
            lock_path=state_dir / "run.lock",
            rules_hash=config.rules_hash,
        ).run(dry_run=dry_run)
        return RunOutcome(result.status, result.run_id, result.report_path, result.checkpoint)


async def run_realtime(
    config: AppConfig, config_path: Path, *, state_dir: Path, report_dir: Path
) -> None:
    settings = load_settings(config_path)
    application = build_application(config_path, os.environ, state_dir=state_dir)
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        policy = (
            ImmediateDispatchPolicy()
            if settings.service.realtime.dispatch_policy == "immediate"
            else MicroBatchDispatchPolicy(timedelta(minutes=settings.service.realtime.micro_batch_interval_minutes))
        )
        processor = ApplicationFactory(create_builtin_registry(), state_dir).create_digest_processor(
            application.components, config, report_dir=report_dir, http=http,
        )
        await RealtimeRuntime(application.components.source, application.components.checkpoint_store, processor, policy).run()


async def probe_delivery(config: AppConfig, *, state_dir: Path) -> None:
    application = build_application(_production_config_path(), os.environ, state_dir=state_dir)
    report = RenderedReport(
        summary="MTI delivery probe: summary and attachment transport check.",
        markdown="# MTI Delivery Probe\n\nThis message does not process source content.\n",
        filename="mti-delivery-probe.md", run_id="probe",
    )
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(prefix="mti-delivery-probe-") as directory:
        path = Path(directory) / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            publisher = application.components.publisher_builder(config, http=http)
            await publisher.send_summary(report)
            await publisher.send_document(report, path)
