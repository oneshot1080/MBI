"""Single composition root for the config-selected application graph."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
import os

import aiohttp

from mti_digest.application.run_digest import RunDigest
from mti_digest.composition.factory import ApplicationComponents, ApplicationFactory, create_builtin_registry
from mti_digest.configuration.loader import load_production_config
from mti_digest.configuration.models import ProductionConfig
from mti_digest.adapters.publishing.telegram import TelegramReportPublisher
from mti_digest.domain.models import Checkpoint, RenderedReport, RunOutcome
from mti_digest.runtime.dispatch import ImmediateDispatchPolicy, MicroBatchDispatchPolicy
from mti_digest.runtime.realtime import RealtimeRuntime


def _production_config_path() -> Path:
    configured = os.environ.get("MTI_CONFIG_PATH")
    if configured:
        return Path(configured)
    runtime = Path("/var/lib/mti-digest/runtime/config/production.toml")
    return runtime if runtime.exists() else Path("config/production.toml")


@dataclass(frozen=True, slots=True)
class Application:
    settings: ProductionConfig
    config: ProductionConfig
    components: ApplicationComponents


def build_application(
    config_path: Path,
    environ: Mapping[str, str],
    *,
    state_dir: Path,
) -> Application:
    """Validate config once and construct the only concrete object graph."""
    settings = load_production_config(config_path, environ)
    components = ApplicationFactory(create_builtin_registry(), state_dir).create(settings)
    return Application(settings, settings, components)


async def bootstrap_triggered(config: ProductionConfig, *, state_dir: Path, report_dir: Path) -> Checkpoint:
    application = build_application(_production_config_path(), os.environ, state_dir=state_dir)
    store = application.components.checkpoint_store
    existing = store.load()
    if existing is not None:
        return existing
    return store.bootstrap(await application.components.source.latest_message_id())


async def run_triggered(
    config: ProductionConfig, *, state_dir: Path, report_dir: Path, dry_run: bool
) -> RunOutcome:
    application = build_application(_production_config_path(), os.environ, state_dir=state_dir)
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        factory = ApplicationFactory(create_builtin_registry(), state_dir)
        configured = factory.create_run(
            application.components, config, report_dir=report_dir, http=http, dry_run=dry_run,
        )
        return await RunDigest().execute(configured.request, configured.dependencies)


async def run_realtime(
    config: ProductionConfig, config_path: Path, *, state_dir: Path, report_dir: Path
) -> None:
    settings = load_production_config(config_path, os.environ)
    application = build_application(config_path, os.environ, state_dir=state_dir)
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        policy = (
            ImmediateDispatchPolicy()
            if settings.service.realtime.dispatch_policy == "immediate"
            else MicroBatchDispatchPolicy(timedelta(minutes=settings.service.realtime.micro_batch_interval_minutes))
        )
        configured = ApplicationFactory(create_builtin_registry(), state_dir).create_run(
            application.components, config, report_dir=report_dir, http=http,
        )
        await RealtimeRuntime(application.components.source, RunDigest(), configured.request, configured.dependencies, policy).run()


async def probe_delivery(config: ProductionConfig, *, state_dir: Path) -> None:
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
