"""Operational command line interface for the scheduled MTI digest."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TextIO

import aiohttp

from .adapters.processing.pipeline import PipelineProcessor
from .adapters.source.telegram import TelegramMessageSource
from .adapters.state.filesystem import FilesystemCheckpointStore
from .codex import CodexRunner
from .config import load_config
from .configuration.loader import load_settings
from .deployment.systemd_compiler import SystemdCompiler
from .errors import AnalysisError, ConfigError, DeliveryError, DigestError, SourceError, StateError, ValidationError
from .models import AppConfig
from .pipeline import DigestPipeline, RunOutcome
from .publisher import TelegramPublisher
from .report import RenderedReport
from .source import TelegramSource
from .state import PipelineState, StateStore
from .runtime.dispatch import ImmediateDispatchPolicy, MicroBatchDispatchPolicy
from .runtime.realtime import RealtimeRuntime


EXIT_OK = 0
EXIT_INTERNAL = 1
EXIT_CONFIG = 10
EXIT_STATE = 20
EXIT_SOURCE = 30
EXIT_CODEX = 40
EXIT_VALIDATION = 50
EXIT_DELIVERY = 60
EXIT_ALREADY_RUNNING = 75

_DEFAULT_CONFIG_PATH = Path("config/production.toml")
_STATE_DIR_ENV = "MTI_STATE_DIR"
_REPORT_DIR_ENV = "MTI_REPORT_DIR"
_SERVICE_STATE_ROOT = Path("/var/lib/mti-digest")
_CODEX_ENV_ALLOWLIST = (
    "PATH", "HOME", "CODEX_HOME", "CODEX_CA_CERTIFICATE", "SSL_CERT_FILE",
    "LANG", "LC_ALL", "LC_CTYPE",
)


@dataclass(slots=True)
class CliDependencies:
    """Injectable boundary for deterministic CLI tests and production wiring."""

    config_path: Path = _DEFAULT_CONFIG_PATH
    load_config: Callable[[Path, Mapping[str, str]], AppConfig] = load_config
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    state_factory: Callable[[], StateStore] = field(default=lambda: StateStore(_state_dir()))
    source_factory: Callable[[AppConfig], TelegramSource] = TelegramSource
    run_pipeline: Callable[[AppConfig, bool], Awaitable[RunOutcome]] | None = None
    bootstrap_pipeline: Callable[[AppConfig], Awaitable[PipelineState]] | None = None
    probe_delivery: Callable[[AppConfig], Awaitable[None]] | None = None
    runtime_validator: Callable[[AppConfig], None] | None = None
    stdout: TextIO = field(default_factory=lambda: sys.stdout)
    stderr: TextIO = field(default_factory=lambda: sys.stderr)

    def __post_init__(self) -> None:
        if self.run_pipeline is None:
            self.run_pipeline = _run_production
        if self.bootstrap_pipeline is None:
            self.bootstrap_pipeline = _bootstrap_production
        if self.probe_delivery is None:
            self.probe_delivery = _probe_delivery
        if self.runtime_validator is None:
            self.runtime_validator = _validate_runtime


def main(argv: Sequence[str] | None = None, deps: CliDependencies | None = None) -> int:
    """Run one operational action and return a stable process exit category."""
    dependencies = deps or CliDependencies()
    parser = _parser(dependencies.config_path)
    try:
        arguments = parser.parse_args(argv)
    except SystemExit as error:
        return int(error.code)
    config_path = Path(arguments.config)
    try:
        if arguments.command == "status":
            _print_status(dependencies)
            return EXIT_OK
        if arguments.command == "compile-deployment":
            _compile_deployment(config_path, Path(arguments.output))
            _write(dependencies.stdout, "deployment plan compiled")
            return EXIT_OK
        config = dependencies.load_config(config_path, dependencies.environ)
        if arguments.command == "realtime":
            asyncio.run(_run_realtime_production(config, config_path))
            return EXIT_OK
        if arguments.command == "validate":
            assert dependencies.runtime_validator is not None
            dependencies.runtime_validator(config)
            _write(dependencies.stdout, "configuration valid")
            return EXIT_OK
        if arguments.command == "probe-delivery":
            assert dependencies.probe_delivery is not None
            asyncio.run(dependencies.probe_delivery(config))
            _write(dependencies.stdout, "delivery probe complete")
            return EXIT_OK
        if arguments.command == "bootstrap":
            state = dependencies.state_factory()
            if state.load() is not None:
                raise StateError("state already initialized; bootstrap is refused")
            assert dependencies.bootstrap_pipeline is not None
            checkpoint = asyncio.run(dependencies.bootstrap_pipeline(config))
            _write(dependencies.stdout, f"bootstrap complete: checkpoint {checkpoint.last_processed_message_id}")
            return EXIT_OK
        assert arguments.command == "run"
        assert dependencies.run_pipeline is not None
        outcome = asyncio.run(dependencies.run_pipeline(config, arguments.dry_run))
        if outcome.status != "no_new_messages":
            _write(dependencies.stdout, f"run {outcome.status}: {outcome.run_id}")
        return EXIT_OK
    except Exception as error:
        code = _exit_code(error)
        _write(dependencies.stderr, _safe_error(error))
        return code


def _parser(default_config: Path) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mti-digest", description="Scheduled MTI Telegram security digest")
    subcommands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("validate", "validate configuration and local Codex readiness"),
        ("bootstrap", "record the current latest message and skip backlog"),
        ("run", "process messages after the committed checkpoint"),
        ("probe-delivery", "send a manual summary and attachment transport probe"),
        ("compile-deployment", "compile validated systemd units into an output directory"),
        ("realtime", "run realtime monitoring with catch-up and graceful flush"),
        ("status", "show local state and latest manifest"),
    ):
        command = subcommands.add_parser(name, help=help_text)
        command.add_argument("--config", type=Path, default=default_config, help="path to the production config entrypoint")
        if name == "compile-deployment":
            command.add_argument("--output", type=Path, required=True, help="empty output directory for generated units")
        if name == "run":
            command.add_argument("--dry-run", action="store_true", help="render without delivery or checkpoint commit")
    return parser


def _print_status(deps: CliDependencies) -> None:
    store = deps.state_factory()
    state = store.load()
    manifests = _manifests(Path(store.state_dir))
    manifest = _latest_manifest(manifests)
    successful = _latest_success(manifests)
    _write(deps.stdout, f"checkpoint: {state.last_processed_message_id if state else 'uninitialized'}")
    _write(deps.stdout, f"last_attempt: {manifest.get('started_at') or manifest.get('completed_at') or 'none'}")
    _write(deps.stdout, f"last_success: {successful.get('completed_at') or successful.get('started_at') or 'none'}")
    _write(deps.stdout, f"last_error_category: {manifest.get('error_category') or 'none'}")
    _write(deps.stdout, f"last_error_detail: {manifest.get('error_detail') or 'none'}")
    _write(deps.stdout, "next_run: managed by mti-digest.timer")


def _manifests(state_dir: Path) -> list[Mapping[str, object]]:
    manifests = state_dir / "manifests"
    candidates: list[Mapping[str, object]] = []
    try:
        for path in manifests.glob("*.json"):
            payload = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                candidates.append(payload)
    except (OSError, json.JSONDecodeError):
        return []
    return candidates


def _latest_manifest(manifests: Sequence[Mapping[str, object]]) -> Mapping[str, object]:
    return max(manifests, key=_manifest_time, default={})


def _latest_success(manifests: Sequence[Mapping[str, object]]) -> Mapping[str, object]:
    return max((item for item in manifests if item.get("status") == "committed"), key=_manifest_time, default={})


def _manifest_time(manifest: Mapping[str, object]) -> str:
    return str(manifest.get("completed_at") or manifest.get("started_at") or "")


def _validate_runtime(config: AppConfig) -> None:
    """Validate local prerequisites without accessing Telegram messages."""
    if not _is_within_service_state(config.telegram.session):
        raise ConfigError("Telegram session path must be inside /var/lib/mti-digest")
    _state_dir().mkdir(parents=True, exist_ok=True)
    _report_dir().mkdir(parents=True, exist_ok=True)
    if not config.telegram.session.exists():
        raise ConfigError("Telegram session file is missing")
    executable = _resolve_executable(config.codex.binary)
    if executable is None:
        raise ConfigError("Codex executable is missing or not executable")
    schema = Path(__file__).with_name("schemas") / "extraction.schema.json"
    try:
        json.loads(schema.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ConfigError("Codex output schema cannot be loaded") from error
    _check_codex_version(executable, config.codex.timeout_seconds)
    _check_codex_auth(executable, config.codex.model, schema, config.codex.timeout_seconds)


def _resolve_executable(binary: Path) -> str | None:
    candidate = str(binary)
    if binary.is_file() and os.access(binary, os.X_OK):
        return candidate
    return shutil.which(candidate)


def _check_codex_version(executable: str, timeout_seconds: int) -> None:
    """Confirm that the configured Codex binary can start without side effects."""
    try:
        completed = subprocess.run(
            [executable, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=max(1, min(timeout_seconds, 30)),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ConfigError("Codex readiness check failed") from error
    if completed.returncode != 0:
        raise ConfigError("Codex readiness check failed")


def _check_codex_auth(executable: str, model: str, schema: Path, timeout_seconds: int) -> None:
    """Confirm usable Codex authentication with a harmless constrained probe."""
    with tempfile.TemporaryDirectory(prefix="mti-digest-validate-") as directory:
        output = Path(directory) / "codex-auth.json"
        try:
            completed = subprocess.run(
                [
                    executable, "exec", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config",
                    "--ignore-rules", "--sandbox", "read-only",
                    "--model", model,
                    "--output-schema", str(schema), "--output-last-message", str(output), "--cd", directory,
                    'Return exactly {"accounts": []}.',
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=_codex_environment(),
                timeout=max(1, min(timeout_seconds, 30)),
                check=False,
            )
            payload = json.loads(output.read_text(encoding="utf-8")) if completed.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            raise ConfigError("Codex authentication/readiness check failed") from error
        if not isinstance(payload, dict) or not isinstance(payload.get("accounts"), list):
            raise ConfigError("Codex authentication/readiness check failed")


def _codex_environment() -> dict[str, str]:
    """Pass only Codex runtime prerequisites, never application credentials."""
    return {
        name: value
        for name in _CODEX_ENV_ALLOWLIST
        if (value := os.environ.get(name)) is not None
    }


async def _bootstrap_production(config: AppConfig) -> PipelineState:
    state = StateStore(_state_dir())
    pipeline = DigestPipeline(config, TelegramSource(config.telegram), state, None, None, report_dir=_report_dir())
    return await pipeline.bootstrap()


async def _run_production(config: AppConfig, dry_run: bool) -> RunOutcome:
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        pipeline = DigestPipeline(
            config,
            TelegramSource(config.telegram),
            StateStore(_state_dir()),
            CodexRunner(config),
            TelegramPublisher(config.telegram, http=http, delivery=config.delivery),
            report_dir=_report_dir(),
        )
        return await pipeline.run(dry_run=dry_run)


async def _run_realtime_production(config: AppConfig, config_path: Path) -> None:
    """Run the config-selected Telegram listener through the recoverable runtime."""
    settings = load_settings(config_path)
    if settings.service.mode != "realtime":
        raise ConfigError("realtime command requires service.mode = 'realtime'")
    source = TelegramMessageSource(config.telegram)
    state = StateStore(_state_dir())
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        pipeline = DigestPipeline(
            config,
            source.legacy_source,
            state,
            CodexRunner(config),
            TelegramPublisher(config.telegram, http=http, delivery=config.delivery),
            report_dir=_report_dir(),
        )
        policy = (
            ImmediateDispatchPolicy()
            if settings.service.realtime.dispatch_policy == "immediate"
            else MicroBatchDispatchPolicy(
                timedelta(minutes=settings.service.realtime.micro_batch_interval_minutes)
            )
        )
        runtime = RealtimeRuntime(
            source,
            FilesystemCheckpointStore(state),
            PipelineProcessor(pipeline),
            policy,
        )
        await runtime.run()


async def _probe_delivery(config: AppConfig) -> None:
    """Confirm Telegram summary and document transport without pipeline state."""
    report = RenderedReport(
        summary="MTI delivery probe: summary and attachment transport check.",
        markdown="# MTI Delivery Probe\n\nThis message does not process source content.\n",
        filename="mti-delivery-probe.md",
        run_id="probe",
    )
    with tempfile.TemporaryDirectory(prefix="mti-delivery-probe-") as directory:
        path = Path(directory) / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        timeout = aiohttp.ClientTimeout(total=60)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            publisher = TelegramPublisher(config.telegram, http=http, delivery=config.delivery)
            await publisher.send_summary(report)
            await publisher.send_document(report, path)


def _compile_deployment(config_path: Path, output_dir: Path) -> None:
    """Write a complete validated plan beneath an explicit output directory."""
    settings = load_settings(config_path)
    plan = SystemdCompiler().compile(settings)
    output_dir.mkdir(parents=True, exist_ok=True)
    if any(output_dir.iterdir()):
        raise ConfigError("deployment output directory must be empty")
    for unit in plan.units:
        if Path(unit.name).name != unit.name:
            raise ConfigError("invalid generated unit name")
        (output_dir / unit.name).write_text(unit.content, encoding="utf-8")


def _state_dir() -> Path:
    return Path(os.environ.get(_STATE_DIR_ENV, "/var/lib/mti-digest"))


def _report_dir() -> Path:
    return Path(os.environ.get(_REPORT_DIR_ENV, str(_state_dir() / "reports")))


def _is_within_service_state(path: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(_SERVICE_STATE_ROOT)
    except ValueError:
        return False
    return True


def _exit_code(error: Exception) -> int:
    if isinstance(error, ConfigError):
        return EXIT_CONFIG
    if isinstance(error, StateError):
        return EXIT_ALREADY_RUNNING if "already running" in str(error).casefold() else EXIT_STATE
    if isinstance(error, SourceError):
        return EXIT_SOURCE
    if isinstance(error, AnalysisError):
        return EXIT_CODEX
    if isinstance(error, ValidationError):
        return EXIT_VALIDATION
    if isinstance(error, DeliveryError):
        return EXIT_DELIVERY
    return EXIT_INTERNAL


def _safe_error(error: Exception) -> str:
    if isinstance(error, DigestError):
        return str(error)
    return "unexpected internal error"


def _write(stream: TextIO, value: str) -> None:
    stream.write(f"{value}\n")
    stream.flush()
