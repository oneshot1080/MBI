"""Operational execution engine with output capture and multi-profile support."""

from __future__ import annotations

import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

from mbi.cli import CliDependencies
from mbi.cli import main as cli_main
from ui._lib.audit import AuditEvent, append_audit_event
from ui._lib.operations import (
    _PRIVILEGED_PREFIX,
    OperationExecutor,
    OperationSpec,
    operation_spec,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def build_operation_argv(spec: OperationSpec, profile_id: str) -> list[str]:
    """Construct command arguments adapted for the given profile."""
    if not profile_id:
        raise ValueError("profile_id is required to build operation argv")

    argv = list(spec.argv)

    if tuple(argv[: len(_PRIVILEGED_PREFIX)]) == _PRIVILEGED_PREFIX:
        return argv

    # If this is a CLI operation, ensure --profile <profile_id> is used
    new_argv: list[str] = []
    skip_next = False
    has_profile = False

    for i, arg in enumerate(argv):
        if skip_next:
            skip_next = False
            continue
        if arg == "--config":
            skip_next = True
            new_argv.extend(["--profile", profile_id])
            has_profile = True
        elif arg == "--profile":
            skip_next = True
            new_argv.extend(["--profile", profile_id])
            has_profile = True
        else:
            new_argv.append(arg)

    if not has_profile:
        new_argv.extend(["--profile", profile_id])

    return new_argv


def execute_operation(
    operation_key: str,
    profile_id: str,
    *,
    confirmed: bool = False,
    extra_env: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Execute a registered operation synchronously and return (exit_code, log_output)."""
    if not profile_id:
        raise ValueError("profile_id is required to execute operation")
    spec = operation_spec(operation_key)
    if spec.confirmation_required and not confirmed:
        raise ValueError(f"Confirmation is required for operation '{operation_key}'.")

    argv = build_operation_argv(spec, profile_id)
    environ = dict(os.environ)
    if extra_env:
        environ.update(extra_env)
    environ["MBI_JOB_HISTORY_SUPPRESS"] = "1"
    environ.setdefault("MBI_JOB_TRIGGER", "manual")

    # Audit intent
    try:
        from datetime import datetime, timezone

        append_audit_event(
            _PROJECT_ROOT,
            AuditEvent(
                action=f"api-operation-{operation_key}-intent",
                timestamp=datetime.now(timezone.utc).isoformat(),
                member=profile_id,
                commit="",
                bundle_hash="",
            ),
        )
    except Exception:
        pass

    # Cross-platform execution resolution for legacy privileged actions
    exec_argv = list(argv)
    if tuple(exec_argv[: len(_PRIVILEGED_PREFIX)]) == _PRIVILEGED_PREFIX:
        action = exec_argv[-1]
        if action == "sync":
            exec_argv = [
                sys.executable,
                str(_PROJECT_ROOT / "scripts" / "apply_deployment.py"),
                "--profile",
                profile_id,
            ]
        elif action == "reset-checkpoint":
            exec_argv = [
                sys.executable,
                str(_PROJECT_ROOT / "scripts" / "reset_checkpoint_to_latest.py"),
                "--profile",
                profile_id,
                "--env-file",
                str(_PROJECT_ROOT / ".env"),
            ]

    exit_code = 1
    log_output = ""

    try:
        if spec.executor is OperationExecutor.CLI:
            stdout = StringIO()
            stderr = StringIO()
            deps = CliDependencies(environ=environ, stdout=stdout, stderr=stderr)
            exit_code = cli_main(argv, deps=deps)
            out_str = stdout.getvalue().strip()
            err_str = stderr.getvalue().strip()
            parts = [p for p in (out_str, err_str) if p]
            log_output = (
                "\n".join(parts)
                if parts
                else f"Command '{' '.join(argv)}' completed with code {exit_code}."
            )
        else:
            completed = subprocess.run(
                exec_argv,
                cwd=_PROJECT_ROOT,
                env=environ,
                shell=False,
                capture_output=True,
                text=True,
                check=False,
                timeout=600,
            )
            exit_code = completed.returncode
            out_str = completed.stdout.strip()
            err_str = completed.stderr.strip()
            parts = [p for p in (out_str, err_str) if p]
            log_output = (
                "\n".join(parts)
                if parts
                else f"Script '{' '.join(exec_argv)}' completed with code {exit_code}."
            )
    except subprocess.TimeoutExpired:
        exit_code = 1
        log_output = "Execution timed out after 600s"
    except Exception as exc:
        exit_code = 1
        log_output = f"Execution failed: {exc}"

    # Audit outcome
    try:
        from datetime import datetime, timezone

        outcome = "succeeded" if exit_code == 0 else "failed"
        append_audit_event(
            _PROJECT_ROOT,
            AuditEvent(
                action=f"api-operation-{operation_key}-{outcome}",
                timestamp=datetime.now(timezone.utc).isoformat(),
                member=profile_id,
                commit=str(exit_code),
                bundle_hash="",
            ),
        )
    except Exception:
        pass

    return exit_code, log_output
