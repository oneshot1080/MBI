"""Non-destructive production-readiness checks for the MTI digest."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mbi.adapters.state.sqlite_schema import SCHEMA_VERSION  # noqa: E402
from mbi.adapters.state.sqlite_store import (  # noqa: E402
    abandoned_migration_file,
    read_outbox_counts,
    read_schema_version,
    run_integrity_check,
)
from mbi.configuration import ProductionConfig, load_production_config  # noqa: E402, I001
from mbi.deployment.systemd_compiler import SystemdCompiler  # noqa: E402

Status = Literal["PASS", "FAIL", "SKIP"]
CommandRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]
GitStatus = Callable[[], str]
_SERVICE_STATE_ROOT = Path("/var/lib/mti-digest")
_SQLITE_STATE_FILENAME = "mti-state.sqlite"
_PLACEHOLDERS = {
    "MTI_API_ID": "1",
    "MTI_API_HASH": "placeholder-api-hash",
    "MTI_SOURCE_SESSION": "/var/lib/mti-digest/telegram/placeholder.session",
    "SNI_SOURCE_SESSION": "/var/lib/sni/placeholder.session",
    "MTI_SOURCE_CHANNEL": "placeholder-channel",
    "MTI_BOT_TOKEN": "placeholder-bot-token",
    "MTI_DESTINATION_CHAT": "1",
    "MTI_CODEX_BIN": "/usr/bin/true",
    "SNI_SOURCE_CHANNEL": "placeholder-sni-channel",
    "SNI_DESTINATION_CHAT": "1",
}


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    status: Status
    detail: str


@dataclass(frozen=True, slots=True)
class Dependencies:
    root: Path
    environ: Mapping[str, str]
    git_status: GitStatus
    run_command: CommandRunner

    @classmethod
    def production(cls) -> Dependencies:
        return cls(
            root=PROJECT_ROOT,
            environ=os.environ,
            git_status=_git_status,
            run_command=_run_command,
        )


def run(mode: str, config_path: Path, deps: Dependencies) -> tuple[CheckResult, ...]:
    """Run checks for one of the supported readiness modes."""
    results = _local_checks(config_path, deps)
    if mode == "local":
        return tuple(results)

    runtime_results, config = _runtime_checks(config_path, deps)
    results.extend(runtime_results)
    if mode == "runtime":
        return tuple(results)

    if config is None or any(result.status == "FAIL" for result in runtime_results):
        results.append(CheckResult("dry-run", "SKIP", "runtime prerequisites did not pass"))
    else:
        results.append(_run_cli_check("dry-run", ("run", "--dry-run"), config_path, deps))
    return tuple(results)


def _local_checks(config_path: Path, deps: Dependencies) -> list[CheckResult]:
    return [
        _check_placeholder_config(config_path, deps.environ),
        _check_deployment_plan(config_path, deps.environ),
        _check_operational_store_for_config(config_path, deps.environ),
        _check_text_file(
            "container configuration", deps.root / "docker-compose.yml", ("services:", "mti-platform:")
        ),
        _check_file("runbook", deps.root / "docs" / "operations-runbook.md"),
        _check_git_worktree(deps.git_status()),
    ]


def check_operational_store(database: Path) -> CheckResult:
    """Verify the SQLite operational store without sending anything.

    Checks the database file exists, the schema version matches, PRAGMA
    integrity_check reports ok, no abandoned migration file remains, and
    reports pending/ambiguous outbox counts. Read-only: only SELECT and
    PRAGMA reads are issued.
    """
    if not database.is_file():
        return CheckResult("operational store", "FAIL", "database file is missing")
    version = read_schema_version(database)
    if version != SCHEMA_VERSION:
        recorded = "unreadable" if version is None else str(version)
        return CheckResult(
            "operational store",
            "FAIL",
            f"schema version {recorded} is not current (expected {SCHEMA_VERSION})",
        )
    if not run_integrity_check(database):
        return CheckResult("operational store", "FAIL", "integrity_check did not report ok")
    staged = abandoned_migration_file(database)
    if staged is not None:
        return CheckResult(
            "operational store", "FAIL", f"abandoned migration file exists: {staged.name}"
        )
    try:
        counts = read_outbox_counts(database)
    except Exception as error:
        return CheckResult("operational store", "FAIL", _error_detail(error))
    return CheckResult(
        "operational store",
        "PASS",
        f"schema {SCHEMA_VERSION}; integrity ok;"
        f" outbox pending={counts.pending} ambiguous={counts.ambiguous}",
    )


def _check_operational_store_for_config(
    config_path: Path, environ: Mapping[str, str]
) -> CheckResult:
    try:
        config = load_production_config(config_path, {**_PLACEHOLDERS, **environ})
    except Exception as error:
        return CheckResult("operational store", "FAIL", _error_detail(error))
    state_directory = getattr(getattr(config, "runtime", None), "state_directory", None)
    if state_directory is None:
        return CheckResult("operational store", "SKIP", "state directory is unknown")
    return check_operational_store(Path(state_directory) / _SQLITE_STATE_FILENAME)


def _check_deployment_plan(config_path: Path, environ: Mapping[str, str]) -> CheckResult:
    """Validate the generated, mode-owned unit/control contract without systemd."""
    try:
        config = load_production_config(config_path, {**_PLACEHOLDERS, **environ})
        plan = SystemdCompiler().compile(config)
    except Exception as error:
        return CheckResult("deployment plan", "FAIL", _error_detail(error))
    timers = sum(unit.name.endswith(".timer") for unit in plan.units)
    if not set(plan.enable) <= {unit.name for unit in plan.units} or not set(plan.start) <= {
        unit.name for unit in plan.units
    }:
        return CheckResult("deployment plan", "FAIL", "invalid generated control set")
    return CheckResult("deployment plan", "PASS", f"{len(plan.units)} units; {timers} timers")


def _runtime_checks(
    config_path: Path, deps: Dependencies
) -> tuple[list[CheckResult], ProductionConfig | None]:
    try:
        config = load_production_config(config_path, deps.environ)
    except Exception as error:
        return [CheckResult("runtime configuration", "FAIL", _error_detail(error))], None

    results = [_check_telegram_session(config), _check_codex_binary(config)]
    state_directory = getattr(getattr(config, "runtime", None), "state_directory", None)
    if state_directory is None:
        results.append(CheckResult("operational store", "SKIP", "state directory is unknown"))
    else:
        results.append(check_operational_store(Path(state_directory) / _SQLITE_STATE_FILENAME))
    if all(result.status == "PASS" for result in results):
        results.append(_run_cli_check("Codex validation", ("validate",), config_path, deps))
    else:
        results.append(
            CheckResult("Codex validation", "SKIP", "runtime prerequisites did not pass")
        )
    return results, config


def _check_placeholder_config(config_path: Path, environ: Mapping[str, str]) -> CheckResult:
    try:
        load_production_config(config_path, {**_PLACEHOLDERS, **environ})
    except Exception as error:
        return CheckResult("configuration", "FAIL", _error_detail(error))
    return CheckResult("configuration", "PASS", "valid with placeholder credentials")


def _check_telegram_session(config: ProductionConfig) -> CheckResult:
    session = config.providers.telegram.session
    target = session.resolve(strict=False)
    state_dir = getattr(getattr(config, "runtime", None), "state_directory", None)
    within_state = False
    if state_dir is not None:
        try:
            target.relative_to(Path(state_dir).resolve(strict=False))
            within_state = True
        except ValueError:
            pass
    if not within_state:
        try:
            target.relative_to(_SERVICE_STATE_ROOT.resolve(strict=False))
            within_state = True
        except ValueError:
            pass
    if not within_state:
        return CheckResult("Telegram session", "FAIL", f"outside state directory ({state_dir})")
    if not session.is_absolute() or not session.is_file() or not os.access(session, os.R_OK):
        return CheckResult("Telegram session", "FAIL", "missing or unreadable")
    return CheckResult("Telegram session", "PASS", "service-compatible")


def _check_codex_binary(config: ProductionConfig) -> CheckResult:
    binary = config.providers.codex.binary
    if not binary.is_absolute() or not binary.is_file() or not os.access(binary, os.X_OK):
        return CheckResult("Codex executable", "FAIL", "missing or not executable")
    return CheckResult("Codex executable", "PASS", "service-compatible")


def _run_cli_check(
    name: str, arguments: Sequence[str], config_path: Path, deps: Dependencies
) -> CheckResult:
    command = (sys.executable, "-m", "mbi", *arguments, "--config", str(config_path))
    try:
        completed = deps.run_command(command)
    except OSError as error:
        return CheckResult(name, "FAIL", _error_detail(error))
    if completed.returncode != 0:
        return CheckResult(name, "FAIL", f"command exited with status {completed.returncode}")
    return CheckResult(name, "PASS", "command completed")


def _check_text_file(name: str, path: Path, required: Sequence[str]) -> CheckResult:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return CheckResult(name, "FAIL", "required file is missing or unreadable")
    if all(value in text for value in required):
        return CheckResult(name, "PASS", "required contract is present")
    return CheckResult(name, "FAIL", "required contract is missing")


def _check_file(name: str, path: Path) -> CheckResult:
    if path.is_file():
        return CheckResult(name, "PASS", "present")
    return CheckResult(name, "FAIL", "required file is missing")


def _check_git_worktree(status: str) -> CheckResult:
    if not status.strip():
        return CheckResult("git worktree", "PASS", "clean")
    return CheckResult("git worktree", "FAIL", "contains uncommitted changes")


def _git_status() -> str:
    completed = _run_command(("git", "status", "--short"))
    if completed.returncode != 0:
        raise OSError("unable to inspect Git worktree")
    return completed.stdout


def _run_command(arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(arguments, capture_output=True, text=True, check=False)


def _error_detail(error: Exception) -> str:
    return type(error).__name__.replace("Error", " error")


def main(argv: Sequence[str] | None = None, deps: Dependencies | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check production readiness without delivering a report"
    )
    parser.add_argument("mode", choices=("local", "runtime", "full"))
    parser.add_argument("--config", type=Path, default=Path("config/production.toml"))
    parser.add_argument(
        "--profile",
        "-p",
        type=str,
        default=None,
        help="channel profile ID to check (e.g. mti, sni)",
    )
    arguments = parser.parse_args(argv)
    config_path = arguments.config
    if arguments.profile:
        from mbi.configuration.profiles import get_profile, resolve_profile_config_path

        prof = get_profile(arguments.profile)
        if prof is None:
            print(f"FAIL: unknown channel profile: {arguments.profile}", file=sys.stderr)
            return 1
        config_path = resolve_profile_config_path(prof)
    results = run(arguments.mode, config_path, deps or Dependencies.production())
    for result in results:
        print(f"{result.status} {result.name}: {result.detail}")
    return 1 if any(result.status == "FAIL" for result in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
