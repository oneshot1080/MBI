"""Single composition root for the config-selected application graph."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import aiohttp

from mti_digest.adapters.processing.pipeline import PipelineProcessor
from mti_digest.adapters.source.telegram import TelegramMessageSource
from mti_digest.adapters.state.filesystem import FilesystemCheckpointStore
from mti_digest.codex import CodexRunner
from mti_digest.composition.factory import ApplicationComponents, ApplicationFactory, create_builtin_registry
from mti_digest.config import load_config
from mti_digest.configuration.loader import load_settings
from mti_digest.configuration.models import ApplicationSettings
from mti_digest.models import AppConfig
from mti_digest.pipeline import DigestPipeline, RunOutcome
from mti_digest.publisher import TelegramPublisher
from mti_digest.report import RenderedReport
from mti_digest.runtime.dispatch import ImmediateDispatchPolicy, MicroBatchDispatchPolicy
from mti_digest.runtime.realtime import RealtimeRuntime
from mti_digest.state import PipelineState, StateStore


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
    source = TelegramMessageSource(config.telegram)
    pipeline = DigestPipeline(config, source.legacy_source, StateStore(state_dir), None, None, report_dir=report_dir)
    return await pipeline.bootstrap()


async def run_triggered(
    config: AppConfig, *, state_dir: Path, report_dir: Path, dry_run: bool
) -> RunOutcome:
    source = TelegramMessageSource(config.telegram)
    state = StateStore(state_dir)
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        pipeline = DigestPipeline(
            config, source.legacy_source, state, CodexRunner(config),
            TelegramPublisher(config.telegram, http=http, delivery=config.delivery), report_dir=report_dir,
        )
        return await pipeline.run(dry_run=dry_run)


async def run_realtime(
    config: AppConfig, config_path: Path, *, state_dir: Path, report_dir: Path
) -> None:
    settings = load_settings(config_path)
    source = TelegramMessageSource(config.telegram)
    state = StateStore(state_dir)
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        pipeline = DigestPipeline(
            config, source.legacy_source, state, CodexRunner(config),
            TelegramPublisher(config.telegram, http=http, delivery=config.delivery), report_dir=report_dir,
        )
        policy = (
            ImmediateDispatchPolicy()
            if settings.service.realtime.dispatch_policy == "immediate"
            else MicroBatchDispatchPolicy(timedelta(minutes=settings.service.realtime.micro_batch_interval_minutes))
        )
        await RealtimeRuntime(source, FilesystemCheckpointStore(state), PipelineProcessor(pipeline), policy).run()


async def probe_delivery(config: AppConfig) -> None:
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
            publisher = TelegramPublisher(config.telegram, http=http, delivery=config.delivery)
            await publisher.send_summary(report)
            await publisher.send_document(report, path)
