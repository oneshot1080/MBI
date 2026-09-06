"""Operational execution engine with output capture and multi-profile support."""

from __future__ import annotations

from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from mti_digest.cli import CliDependencies, main as cli_main
from mti_digest.configuration.profiles import get_profile, resolve_profile_config_path
from ui._lib.audit import AuditEvent, append_audit_event
from ui._lib.operations import (
    OPERATION_REGISTRY,
    OperationExecutor,
    OperationSpec,
    operation_spec,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def build_operation_argv(spec: OperationSpec, profile_id: str) -> list[str]:
    """Construct command arguments adapted for the given profile."""
    argv = list(spec.argv)
    profile = get_profile(profile_id)

    # If this is a CLI operation and uses config arguments, adapt to profile
    if spec.executor is OperationExecutor.CLI:
        # If --config config/production.toml is present, replace with --profile <profile_id>
        new_argv: list[str] = []
        skip_next = False
        for i, arg in enumerate(argv):
            if skip_next:
                skip_next = False
                continue
            if arg == "--config":
                skip_next = True
                new_argv.extend(["--profile", profile_id])
            else:
                new_argv.append(arg)
        return new_argv

    # For script operations, adapt config path if profile has custom config
    if profile and profile.config_file:
        config_path = f"config/{profile.config_file}"
        new_argv = []
        skip_next = False
        for i, arg in enumerate(argv):
            if skip_next:
                skip_next = False
                continue
            if arg == "--config":
                new_argv.extend(["--config", config_path])
                skip_next = True
            else:
                new_argv.append(arg)
        return new_argv

    return argv


def execute_operation(
    operation_key: str,
    profile_id: str = "mti",
    *,
    confirmed: bool = False,
    extra_env: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Execute a registered operation synchronously and return (exit_code, log_output)."""
    spec = operation_spec(operation_key)
    if spec.confirmation_required and not confirmed:
        raise ValueError(f"Confirmation is required for operation '{operation_key}'.")

    argv = build_operation_argv(spec, profile_id)
    environ = dict(os.environ)
    if extra_env:
        environ.update(extra_env)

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
            log_output = "\n".join(parts) if parts else f"Command '{' '.join(argv)}' completed with code {exit_code}."
        else:
            completed = subprocess.run(
                argv,
                cwd=_PROJECT_ROOT,
                env=environ,
                shell=False,
                capture_output=True,
                text=True,
                check=False,
            )
            exit_code = completed.returncode
            out_str = completed.stdout.strip()
            err_str = completed.stderr.strip()
            parts = [p for p in (out_str, err_str) if p]
            log_output = "\n".join(parts) if parts else f"Script '{' '.join(argv)}' completed with code {exit_code}."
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
