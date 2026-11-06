"""Thin operational CLI over the validated production application."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, TextIO

from mbi.application.incident_ports import (
    STATUS_DEFAULT_LIMIT,
    STATUS_MAX_LIMIT,
    IncidentAuditReader,
)
from mbi.composition.application import build_application, build_profile_application
from mbi.composition.builtins import open_audit_reader, run_state_migration
from mbi.configuration.discovery import discover_profiles, load_profile
from mbi.configuration.loader import load_production_config, load_profile_config
from mbi.configuration.models import ProductionConfig, ProfileConfig
from mbi.deployment.models import DeploymentPlan
from mbi.deployment.systemd_compiler import SystemdCompiler
from mbi.domain.models import Checkpoint, RunOutcome
from mbi.errors import (
    AnalysisError,
    ConfigError,
    DeliveryError,
    DigestError,
    SourceError,
    StateError,
    ValidationError,
)

EXIT_OK = 0
EXIT_INTERNAL = 1
EXIT_CONFIG = 10
EXIT_STATE = 20
EXIT_SOURCE = 30
EXIT_CODEX = 40
EXIT_VALIDATION = 50
EXIT_DELIVERY = 60
EXIT_ALREADY_RUNNING = 75

_SYSTEMD_UNIT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@+-]*\.(?:service|timer)")

_STATE_DIR_ENV = "MTI_STATE_DIR"
_SQLITE_STATE_FILENAME = "state.sqlite"
_LEGACY_SQLITE_STATE_FILENAME = "mti-state.sqlite"
_SERVICE_STATE_ROOT = Path("/var/lib/mti-digest")
_CODEX_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "CODEX_HOME",
    "CODEX_CA_CERTIFICATE",
    "SSL_CERT_FILE",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "http_proxy",
    "https_proxy",
    "ALL_PROXY",
    "all_proxy",
    "NO_PROXY",
    "no_proxy",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "COMSPEC",
    "PATHEXT",
)
_JOB_HISTORY_SUPPRESS_ENV = "MBI_JOB_HISTORY_SUPPRESS"
_JOB_TRIGGER_ENV = "MBI_JOB_TRIGGER"
_JOB_UNIT_ENV = "MBI_JOB_UNIT"
_ADMIN_STATE_DIR_ENV = "MBI_ADMIN_STATE_DIR"


class ApplicationOperations(Protocol):
    @property
    def config(self) -> ProductionConfig | ProfileConfig: ...

    async def bootstrap(self) -> Checkpoint: ...
    async def run(self, *, dry_run: bool = False, report_dir: Path | None = None) -> RunOutcome: ...
    async def realtime(self, *, report_dir: Path | None = None) -> None: ...
    async def probe(self) -> None: ...


class StateMigrationResult(Protocol):
    checkpoint: int
    manifest_count: int
    source_hash: str
    database_path: Path


@dataclass(slots=True)
class CliDependencies:
    """Injectable CLI boundaries; production defaults remain concrete-free here."""

    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    load_config: Callable[[Path, Mapping[str, str]], ProductionConfig] = load_production_config
    load_application: Callable[..., ApplicationOperations] = build_application
    load_profile_application: Callable[..., ApplicationOperations] | None = (
        build_profile_application
    )
    validate_runtime: Callable[[Any], None] | None = None
    compile_deployment: Callable[..., None] | None = None
    migrate_state: Callable[[Path, Path, Path], StateMigrationResult] | None = None
    open_audit_reader: Callable[[Path], IncidentAuditReader] | None = None
    stdout: TextIO = field(default_factory=lambda: sys.stdout)
    stderr: TextIO = field(default_factory=lambda: sys.stderr)


def _handle_profiles_command(dependencies: CliDependencies) -> int:
    profiles_list = discover_profiles(Path("config/profiles"))
    lines = [
        f"{'ID':<10} {'STATUS':<10} {'DOMAIN':<32} {'NAME'}",
        "-" * 80,
    ]
    for p in profiles_list:
        status = "enabled" if p.enabled else "disabled"
        lines.append(f"{p.id:<10} {status:<10} {p.domain:<32} {p.name}")
    _write(dependencies.stdout, "\n".join(lines))
    return EXIT_OK


def _handle_compile_deployment(
    arguments: argparse.Namespace,
    dependencies: CliDependencies,
) -> int:
    config_path = Path(arguments.config) if getattr(arguments, "config", None) else None
    profile_id = getattr(arguments, "profile", None)
    output_dir = Path(arguments.output)
    if dependencies.compile_deployment is not None:
        if config_path is not None:
            config: Any = dependencies.load_config(config_path, dependencies.environ)
        elif profile_id:
            app = (dependencies.load_profile_application or build_profile_application)(
                profile_id, dependencies.environ
            )
            config = app.config
        else:
            config = dependencies.load_config(Path("config/production.toml"), dependencies.environ)
        dependencies.compile_deployment(config, output_dir)
    else:
        config_obj = (
            dependencies.load_config(config_path, dependencies.environ)
            if config_path is not None
            else None
        )
        _compile_deployment(
            config=config_obj,
            output_dir=output_dir,
            profile_id=profile_id,
            deps=dependencies,
        )
    _write(dependencies.stdout, "deployment plan compiled")
    return EXIT_OK


def _handle_migrate_state(
    arguments: argparse.Namespace,
    dependencies: CliDependencies,
) -> int:
    config_path = Path(arguments.config) if getattr(arguments, "config", None) else None
    if config_path is not None:
        dependencies.load_config(config_path, dependencies.environ)
    result = (dependencies.migrate_state or run_state_migration)(
        Path(arguments.source), Path(arguments.backup), Path(arguments.output)
    )
    _write(
        dependencies.stdout,
        f"migration complete: checkpoint {result.checkpoint}, "
        f"{result.manifest_count} manifests, source hash {result.source_hash}",
    )
    return EXIT_OK


def _handle_incident_cli(
    profile_id: str,
    arguments: argparse.Namespace,
    dependencies: CliDependencies,
) -> int:
    db_path = getattr(arguments, "state_db", None)
    if db_path is not None:
        return _run_incident_command(dependencies, arguments, database_path=Path(db_path))
    try:
        if dependencies.load_profile_application is not None:
            application = dependencies.load_profile_application(profile_id, dependencies.environ)
        elif dependencies.load_application is not None:
            application = dependencies.load_application(profile_id, dependencies.environ)
        else:
            application = build_profile_application(profile_id, dependencies.environ)
        resolved_db = (
            application.config.runtime.database
            if hasattr(application.config, "runtime")
            and hasattr(application.config.runtime, "database")
            else None
        )
    except Exception:
        resolved_db = None
    return _run_incident_command(dependencies, arguments, database_path=resolved_db)


def _require_profile(
    arguments: argparse.Namespace,
    parser: argparse.ArgumentParser,
    deps: CliDependencies | None = None,
) -> str:
    profile_id = getattr(arguments, "profile", None)
    if not profile_id:
        if getattr(arguments, "config", None) is not None:
            return "mti"
        if deps is not None:
            _write(deps.stderr, f"{parser.prog}: error: --profile is required")
        parser.error("--profile is required")
    return str(profile_id)


def _dispatch_application_command(
    command: str,
    application: ApplicationOperations,
    arguments: argparse.Namespace,
    dependencies: CliDependencies,
) -> None:
    if command == "validate":
        (dependencies.validate_runtime or _validate_runtime)(application.config)
        _write(dependencies.stdout, "configuration valid")
    elif command == "bootstrap":
        checkpoint = asyncio.run(application.bootstrap())
        _write(
            dependencies.stdout,
            f"bootstrap complete: checkpoint {checkpoint.last_processed_message_id}",
        )
    elif command == "probe-delivery":
        asyncio.run(application.probe())
        _write(dependencies.stdout, "delivery probe complete")
    elif command == "realtime":
        if application.config.service.mode != "realtime":
            raise ConfigError("realtime command requires service.mode = 'realtime'")
        asyncio.run(_run_realtime(application))
    else:
        outcome = asyncio.run(application.run(dry_run=arguments.dry_run))
        if outcome.status != "no_new_messages":
            _write(dependencies.stdout, f"run {outcome.status}: {outcome.run_id}")


def main(argv: Sequence[str] | None = None, deps: CliDependencies | None = None) -> int:
    dependencies = deps or CliDependencies()
    parser = _parser()
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    exit_code = EXIT_INTERNAL
    history: tuple[Any, str] | None = None
    history_error: str | None = None
    try:
        arguments = parser.parse_args(argv)
        command = arguments.command

        if command == "profiles":
            exit_code = _handle_profiles_command(dependencies)
            return exit_code
        if command == "compile-deployment":
            exit_code = _handle_compile_deployment(arguments, dependencies)
            return exit_code
        if command == "migrate-state":
            exit_code = _handle_migrate_state(arguments, dependencies)
            return exit_code

        profile_id = _require_profile(arguments, parser, dependencies)

        if command in ("incident-status", "incident-show", "incident-explain"):
            exit_code = _handle_incident_cli(profile_id, arguments, dependencies)
            return exit_code

        history = _start_external_job_history(command, profile_id, raw_argv, dependencies.environ)

        if dependencies.load_profile_application is not None:
            application = dependencies.load_profile_application(profile_id, dependencies.environ)
        elif dependencies.load_application is not None:
            application = dependencies.load_application(profile_id, dependencies.environ)
        else:
            application = build_profile_application(profile_id, dependencies.environ)

        if command == "status":
            state_dir = (
                application.config.runtime.database.parent
                if hasattr(application.config, "runtime")
                and hasattr(application.config.runtime, "database")
                else _state_dir(dependencies.environ)
            )
            db_path = (
                application.config.runtime.database
                if hasattr(application.config, "runtime")
                and hasattr(application.config.runtime, "database")
                else None
            )
            _print_status(dependencies, state_dir, database_path=db_path)
            exit_code = EXIT_OK
            return exit_code

        _dispatch_application_command(command, application, arguments, dependencies)
        exit_code = EXIT_OK
        return exit_code
    except SystemExit as error:
        exit_code = error.code if isinstance(error.code, int) else 1
        return exit_code
    except Exception as error:
        history_error = _safe_error(error)
        _write(dependencies.stderr, history_error)
        exit_code = _exit_code(error)
        return exit_code
    finally:
        if history is not None:
            _finish_external_job_history(history, exit_code, dependencies, history_error)


async def _run_realtime(application: ApplicationOperations) -> None:
    """Convert service stop signals into an orderly realtime shutdown."""
    task = asyncio.create_task(application.realtime())
    loop = asyncio.get_running_loop()
    registered: list[signal.Signals] = []
    for signum in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(signum, task.cancel)
        except (NotImplementedError, RuntimeError, ValueError):
            continue
        registered.append(signum)
    try:
        await task
    except asyncio.CancelledError:
        pass
    finally:
        for signum in registered:
            loop.remove_signal_handler(signum)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mbi", description="MBI Profile-First Intelligence Platform"
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("validate", "validate configuration and local Codex readiness"),
        ("bootstrap", "record the current latest message and skip backlog"),
        ("run", "process messages after the committed checkpoint"),
        ("probe-delivery", "send a manual summary and attachment transport probe"),
        ("compile-deployment", "compile validated systemd units into an output directory"),
        ("migrate-state", "import validated legacy filesystem state into sqlite"),
        ("realtime", "run realtime monitoring with catch-up and graceful flush"),
        ("status", "show local state and latest manifest"),
        ("profiles", "list all configured channel profiles and their statuses"),
        ("incident-status", "list recent incidents without raw message text"),
        ("incident-show", "show one incident by exact incident id"),
        ("incident-explain", "explain one observation decision by exact message id"),
    ):
        command = subcommands.add_parser(name, help=help_text)
        if name == "profiles":
            continue
        if name == "compile-deployment":
            command.add_argument(
                "--config", type=Path, required=False, help="production config entrypoint"
            )
            command.add_argument(
                "--profile", "-p", type=str, required=False, help="channel profile ID"
            )
            command.add_argument(
                "--output", type=Path, required=True, help="empty output directory"
            )
            continue
        if name == "migrate-state":
            command.add_argument(
                "--config", type=Path, required=False, help="production config entrypoint"
            )
            command.add_argument(
                "--source", type=Path, required=True, help="legacy filesystem state directory"
            )
            command.add_argument(
                "--backup",
                type=Path,
                required=True,
                help="verified tar.gz backup of the state directory",
            )
            command.add_argument(
                "--output", type=Path, required=True, help="target sqlite database path"
            )
            continue
        command.add_argument(
            "--config",
            type=Path,
            required=False,
            help="production config entrypoint",
        )
        command.add_argument(
            "--profile",
            "-p",
            type=str,
            default=None,
            help="channel profile ID (e.g. mti, sni)",
        )
        if name in ("status", "incident-status", "incident-show", "incident-explain"):
            command.add_argument(
                "--state-db",
                type=Path,
                required=False,
                help="explicit sqlite database path, overrides config and environment",
            )
        if name == "run":
            command.add_argument(
                "--dry-run",
                action="store_true",
                help="render without delivery or checkpoint commit",
            )
        if name == "incident-status":
            command.add_argument(
                "--limit",
                type=int,
                default=STATUS_DEFAULT_LIMIT,
                help=f"bounded summary count, default {STATUS_DEFAULT_LIMIT},"
                f" max {STATUS_MAX_LIMIT}",
            )
        if name == "incident-show":
            command.add_argument(
                "--incident-id",
                type=str,
                required=True,
                help="exact incident id to inspect",
            )
        if name == "incident-explain":
            command.add_argument(
                "--message-id",
                type=int,
                required=True,
                help="exact source message id to explain",
            )
    return parser


def _start_external_job_history(
    command: str,
    profile_id: str,
    argv: Sequence[str],
    environ: Mapping[str, str],
) -> tuple[Any, str] | None:
    if environ.get(_JOB_HISTORY_SUPPRESS_ENV):
        return None
    try:
        from mbi_api.job_store import JobStore

        db_path = Path(environ.get(_ADMIN_STATE_DIR_ENV, "/var/lib/mbi/admin")) / "jobs.sqlite"
        store = JobStore(db_path=db_path, mark_orphans=False)
        job = store.create_job(
            profile_id,
            command,
            command,
            metadata={
                "runner": "external-cli",
                "trigger": _job_trigger(command, environ),
                "service_unit": environ.get(_JOB_UNIT_ENV),
                "argv": ["mbi", *argv],
            },
        )
        store.update_job_status(job.id, "running")
        return store, job.id
    except Exception:
        return None


def _finish_external_job_history(
    history: tuple[Any, str],
    exit_code: int,
    deps: CliDependencies,
    error_message: str | None,
) -> None:
    store, job_id = history
    try:
        log_output = _history_log_output(deps, exit_code, error_message)
        store.update_job_status(
            job_id,
            "succeeded" if exit_code == EXIT_OK else "failed",
            exit_code=exit_code,
            log_output=log_output,
            error_message=error_message,
        )
    except Exception:
        pass


def _job_trigger(command: str, environ: Mapping[str, str]) -> str:
    if command == "realtime":
        return "realtime"
    return environ.get(_JOB_TRIGGER_ENV) or ("systemd" if environ.get("INVOCATION_ID") else "cli")


def _history_log_output(deps: CliDependencies, exit_code: int, error_message: str | None) -> str:
    parts: list[str] = []
    for stream in (deps.stdout, deps.stderr):
        getvalue = getattr(stream, "getvalue", None)
        if callable(getvalue):
            value = str(getvalue()).strip()
            if value:
                parts.append(value)
    if error_message and error_message not in parts:
        parts.append(error_message)
    return "\n".join(parts) or f"mbi command exited with code {exit_code}"


def _compile_deployment(
    config: ProductionConfig | ProfileConfig | None,
    output_dir: Path,
    profile_id: str | None = None,
    deps: CliDependencies | None = None,
) -> None:
    compiler = SystemdCompiler()
    environ = deps.environ if deps else os.environ
    if profile_id:
        metadata = load_profile(Path("config/profiles"), profile_id)
        p_config = load_profile_config(Path("config/profiles") / profile_id, environ)
        plan = compiler.compile_profile(metadata, p_config)
    elif config is not None:
        plan = compiler.compile(config)
    else:
        profiles = discover_profiles(Path("config/profiles"))
        pairs = [
            (p, load_profile_config(Path("config/profiles") / p.id, environ))
            for p in profiles
            if p.enabled
        ]
        platform_plan = compiler.compile_platform(pairs)
        plan = DeploymentPlan(
            units=platform_plan.units,
            managed=platform_plan.managed,
            enable=platform_plan.enable,
            start=platform_plan.start,
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    if any(output_dir.iterdir()):
        raise ConfigError("deployment output directory must be empty")
    desired = tuple(unit.name for unit in plan.units)
    for names in (desired, plan.managed, plan.enable, plan.start):
        for name in names:
            if _SYSTEMD_UNIT_NAME.fullmatch(name) is None:
                raise ConfigError("invalid deployment unit name")
    if not set(desired) <= set(plan.managed):
        raise ConfigError("desired deployment unit is not managed")
    if not set(plan.enable) <= set(desired) or not set(plan.start) <= set(desired):
        raise ConfigError("deployment control unit is not desired")
    staging_dir = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.", dir=output_dir.parent))
    try:
        for unit in plan.units:
            (staging_dir / unit.name).write_text(unit.content, encoding="utf-8")
        for filename, names in (
            (".managed-units", plan.managed),
            (".enable-units", plan.enable),
            (".start-units", plan.start),
        ):
            (staging_dir / filename).write_text(
                "".join(f"{name}\n" for name in names), encoding="utf-8"
            )
        output_dir.rmdir()
        staging_dir.replace(output_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def _run_incident_command(
    deps: CliDependencies,
    arguments: argparse.Namespace,
    config_path: Path | None = None,
    database_path: Path | None = None,
) -> int:
    """Dispatch read-only incident audit commands without touching runtime state."""
    database = (
        getattr(arguments, "state_db", None)
        or database_path
        or _audit_database(deps, arguments, config_path=config_path)
    )
    reader = (deps.open_audit_reader or open_audit_reader)(database)
    command = arguments.command
    if command == "incident-status":
        _print_incident_status(deps, reader, arguments.limit)
    elif command == "incident-show":
        _print_incident_show(deps, reader, arguments.incident_id)
    else:
        _print_incident_explain(deps, reader, arguments.message_id)
    return EXIT_OK


def _audit_database(
    deps: CliDependencies, arguments: argparse.Namespace, config_path: Path | None = None
) -> Path:
    state_db = getattr(arguments, "state_db", None)
    if state_db is not None:
        return Path(state_db)
    target_config = config_path or (
        Path(arguments.config) if getattr(arguments, "config", None) is not None else None
    )
    if target_config is not None:
        loaded = deps.load_config(target_config, deps.environ)
        target = loaded.runtime.state_directory / _SQLITE_STATE_FILENAME
        return target if target.is_file() or not (loaded.runtime.state_directory / _LEGACY_SQLITE_STATE_FILENAME).is_file() else (loaded.runtime.state_directory / _LEGACY_SQLITE_STATE_FILENAME)
    fallback_dir = _state_dir(deps.environ)
    target = fallback_dir / _SQLITE_STATE_FILENAME
    return target if target.is_file() or not (fallback_dir / _LEGACY_SQLITE_STATE_FILENAME).is_file() else (fallback_dir / _LEGACY_SQLITE_STATE_FILENAME)


def _print_incident_status(deps: CliDependencies, reader: IncidentAuditReader, limit: int) -> None:
    """Print bounded incident summaries; read-only, never raw message text."""
    if limit < 1:
        raise ConfigError("incident-status limit must be a positive integer")
    entries = reader.list_status(limit=min(limit, STATUS_MAX_LIMIT))
    counts = reader.outbox_counts()
    _write(deps.stdout, f"incidents: {len(entries)}")
    _write(deps.stdout, f"outbox: pending={counts.pending} ambiguous={counts.ambiguous}")
    for entry in entries:
        _write(
            deps.stdout,
            f"{entry.incident_id}"
            f" | observations={entry.observation_count}"
            f" revisions={entry.revision_count}"
            f" | last_seen={entry.last_seen_at.isoformat()}",
        )


def _print_incident_show(
    deps: CliDependencies, reader: IncidentAuditReader, incident_id: str
) -> None:
    """Print exact-match incident detail; read-only, never raw message text."""
    detail = reader.get_detail(incident_id)
    if detail is None:
        raise StateError(f"unknown incident {incident_id!r}")
    incident = detail.incident
    observations = ", ".join(str(item) for item in detail.observation_ids) or "none"
    revisions = ", ".join(detail.revision_ids) or "none"
    identity = ", ".join(incident.identity_keys) or "none"
    _write(deps.stdout, f"incident_id: {incident.incident_id}")
    _write(deps.stdout, f"first_seen_at: {incident.first_seen_at.isoformat()}")
    _write(deps.stdout, f"last_seen_at: {incident.last_seen_at.isoformat()}")
    _write(deps.stdout, f"identity_keys: {identity}")
    _write(deps.stdout, f"observations: {observations}")
    _write(deps.stdout, f"revisions: {revisions}")
    _write(deps.stdout, f"observation_count: {len(detail.observation_ids)}")
    _write(deps.stdout, f"revision_count: {len(detail.revision_ids)}")


def _print_incident_explain(
    deps: CliDependencies, reader: IncidentAuditReader, message_id: int
) -> None:
    """Print the auditable decision trail for one exact message id."""
    explanation = reader.explain_observation(message_id)
    if explanation is None:
        raise StateError(f"unknown observation {message_id!r}")
    reasons = ", ".join(explanation.reason_codes) or "none"
    anchors = ", ".join(explanation.candidate_ids) or "none"
    facts = ", ".join(explanation.material_fact_types) or "none"
    _write(deps.stdout, f"message_id: {explanation.message_id}")
    _write(
        deps.stdout,
        f"incident_id: {explanation.incident_id if explanation.incident_id else 'none'}",
    )
    _write(deps.stdout, f"decision: {explanation.decision_kind}")
    _write(deps.stdout, f"reason_codes: {reasons}")
    _write(deps.stdout, f"identity_confidence: {explanation.identity_confidence}")
    _write(deps.stdout, f"matched_anchors: {anchors}")
    _write(deps.stdout, f"material_facts: {facts}")


def _print_status(
    deps: CliDependencies, state_dir: Path, database_path: Path | None = None
) -> None:
    state_path = state_dir / "state.json"
    sqlite_path = database_path or (
        state_dir / _SQLITE_STATE_FILENAME
        if (state_dir / _SQLITE_STATE_FILENAME).is_file()
        or not (state_dir / _LEGACY_SQLITE_STATE_FILENAME).is_file()
        else state_dir / _LEGACY_SQLITE_STATE_FILENAME
    )
    checkpoint = "uninitialized"
    if sqlite_path.is_file():
        try:
            from mbi.adapters.state.sqlite_store import read_checkpoint_message_id

            val = read_checkpoint_message_id(sqlite_path)
            if val is not None:
                checkpoint = str(val)
        except (OSError, sqlite3.Error, StateError, ValueError, TypeError):
            pass
    if checkpoint == "uninitialized":
        try:
            payload = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(
                payload.get("last_processed_message_id"), int
            ):
                checkpoint = str(payload["last_processed_message_id"])
        except (OSError, json.JSONDecodeError):
            pass
    manifests = _manifests(state_dir)
    latest = _latest_manifest(manifests)
    successful = _latest_success(manifests)
    _write(deps.stdout, f"checkpoint: {checkpoint}")
    _write(
        deps.stdout,
        f"last_attempt: {latest.get('started_at') or latest.get('completed_at') or 'none'}",
    )
    _write(
        deps.stdout,
        f"last_success: {successful.get('completed_at') or successful.get('started_at') or 'none'}",
    )
    _write(deps.stdout, f"last_error_category: {latest.get('error_category') or 'none'}")
    _write(deps.stdout, f"last_error_detail: {latest.get('error_detail') or 'none'}")
    _write(deps.stdout, "next_run: managed by systemd deployment plan")


def _manifests(state_dir: Path) -> list[Mapping[str, object]]:
    result: list[Mapping[str, object]] = []
    for path in (state_dir / "manifests").glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict):
            result.append(payload)
    return result


def _manifest_time(manifest: Mapping[str, object]) -> str:
    return str(manifest.get("completed_at") or manifest.get("started_at") or "")


def _latest_manifest(manifests: Sequence[Mapping[str, object]]) -> Mapping[str, object]:
    return max(manifests, key=_manifest_time, default={})


def _latest_success(manifests: Sequence[Mapping[str, object]]) -> Mapping[str, object]:
    return max(
        (item for item in manifests if item.get("status") == "committed"),
        key=_manifest_time,
        default={},
    )


def _validate_runtime(config: ProductionConfig | ProfileConfig) -> None:
    if isinstance(config, ProfileConfig):
        telegram = config.providers.get("telegram", {})
        session_val = telegram.get("session")
        if session_val:
            session = Path(str(session_val))
            state_dir = config.runtime.lock_directory.parent
            if not _is_within_service_state(session, state_dir):
                raise ConfigError(
                    f"Telegram session path must be inside state directory ({state_dir}) or /var/lib/mbi"
                )
        codex = config.providers.get("codex", {})
        binary_val = codex.get("binary")
        if binary_val:
            executable = _resolve_executable(Path(str(binary_val)))
            if executable is None:
                raise ConfigError("Codex executable is missing or not executable")
            schema = Path(__file__).with_name("schemas") / "extraction.schema.json"
            try:
                json.loads(schema.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise ConfigError("Codex output schema cannot be loaded") from error
            timeout = getattr(config.resilience, "codex_timeout_seconds", 600)
            model = str(codex.get("model", ""))
            _check_codex_version(executable, timeout)
            _check_codex_auth(executable, model, schema, timeout)
        return

    session = config.providers.telegram.session
    state_dir = config.runtime.state_directory
    if not _is_within_service_state(session, state_dir):
        raise ConfigError(
            f"Telegram session path must be inside state directory ({state_dir}) or /var/lib/mti-digest"
        )
    if not session.exists():
        raise ConfigError("Telegram session file is missing")
    if getattr(config.providers, "codex", None) is not None:
        executable = _resolve_executable(config.providers.codex.binary)
        if executable is None:
            raise ConfigError("Codex executable is missing or not executable")
        schema = Path(__file__).with_name("schemas") / "extraction.schema.json"
        try:
            json.loads(schema.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ConfigError("Codex output schema cannot be loaded") from error
        _check_codex_version(executable, config.resilience.codex_timeout_seconds)
        _check_codex_auth(
            executable, config.providers.codex.model, schema, config.resilience.codex_timeout_seconds
        )


def _resolve_executable(binary: Path) -> str | None:
    candidate = str(binary)
    return candidate if binary.is_file() and os.access(binary, os.X_OK) else shutil.which(candidate)


def _check_codex_version(executable: str, timeout_seconds: int) -> None:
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
    with tempfile.TemporaryDirectory(prefix="mti-digest-validate-") as directory:
        output = Path(directory) / "codex-auth.json"
        try:
            completed = subprocess.run(
                [
                    executable,
                    "exec",
                    "--ephemeral",
                    "--skip-git-repo-check",
                    "--ignore-user-config",
                    "--ignore-rules",
                    "--sandbox",
                    "read-only",
                    "--model",
                    model,
                    "--output-schema",
                    str(schema),
                    "--output-last-message",
                    str(output),
                    "--cd",
                    directory,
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
            payload = (
                json.loads(output.read_text(encoding="utf-8"))
                if completed.returncode == 0
                else None
            )
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            raise ConfigError(
                f"Codex authentication/readiness check failed: {type(error).__name__} ({error})"
            ) from error
        if not isinstance(payload, dict) or not isinstance(payload.get("accounts"), list):
            err = completed.stderr.strip() or completed.stdout.strip()
            err_lower = err.casefold()
            if any(
                marker in err_lower
                for marker in (
                    "usage limit",
                    "rate limit",
                    "rate_limit",
                    "quota",
                    "too many requests",
                    "429",
                )
            ):
                sys.stderr.write(
                    f"Warning: Codex authenticated successfully but is temporarily rate-limited upstream: {err}\n"
                )
                return
            raise ConfigError(
                f"Codex authentication/readiness check failed: exit={completed.returncode}, err={err}"
            )


def _codex_environment() -> dict[str, str]:
    return {
        name: value for name in _CODEX_ENV_ALLOWLIST if (value := os.environ.get(name)) is not None
    }


def _state_dir(environ: Mapping[str, str]) -> Path:
    return Path(
        environ.get("MBI_STATE_DIR") or environ.get(_STATE_DIR_ENV, str(_SERVICE_STATE_ROOT))
    )


def _is_within_service_state(path: Path, state_dir: Path | None = None) -> bool:
    target = path.resolve(strict=False)
    if state_dir is not None:
        try:
            target.relative_to(state_dir.resolve(strict=False))
            return True
        except ValueError:
            pass
    try:
        target.relative_to(_SERVICE_STATE_ROOT.resolve(strict=False))
        return True
    except ValueError:
        return False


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
    return f"{type(error).__name__}: {error}"


def _write(stream: TextIO, value: str) -> None:
    stream.write(f"{value}\n")
    stream.flush()


__all__ = ["CliDependencies", "main"]
