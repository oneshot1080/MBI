"""Closed operation registry and mode-aware activation decisions."""

from __future__ import annotations

import subprocess
import sys
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Mapping
from zoneinfo import ZoneInfo

from mbi.configuration.models import ProductionConfig
from mbi.deployment.systemd_compiler import SystemdCompiler
from ui._lib.audit import AuditEvent, append_audit_event
from ui._lib.checkout import ConfigChange
from ui._lib.cli_runner import run_cli
from ui._lib.contracts import UiOperation, UiResult

_CONFIG_ARGUMENTS = ("--config", "config/production.toml")
_PRIVILEGED_PREFIX = (
    "/usr/bin/sudo",
    "--non-interactive",
    "/usr/local/libexec/mbi-admin-privileged",
)
_PROJECT_ROOT = Path(__file__).resolve().parents[2]

Clock = Callable[[ZoneInfo], datetime]


def _system_clock(zone: ZoneInfo) -> datetime:
    return datetime.now(zone)


class OperationRisk(str, Enum):
    """Fixed operator-facing risk categories."""

    READ_ONLY = "read-only"
    EXTERNAL_DELIVERY = "external-delivery"
    CHECKPOINT_CHANGE = "checkpoint-change"
    LOCAL_ARTIFACT = "local-artifact"


class OperationArea(str, Enum):
    """Page that is approved to expose an operation."""

    OPERATIONS = "operations"
    MAINTENANCE = "maintenance"


class OperationExecutor(str, Enum):
    """Closed execution boundary selected by registry metadata."""

    CLI = "cli"
    SCRIPT = "script"


class ActivationMode(str, Enum):
    """When a committed configuration should activate its service."""

    SCHEDULED = "scheduled"
    IMMEDIATE = "immediate"


class ActivationOutcome(str, Enum):
    """Fixed deployment/start states safe for audit and UI decisions."""

    REFUSED = "refused"
    DEPLOYMENT_FAILED = "deployment-failed"
    DEPLOYED = "deployed"
    DEPLOYED_START_REFUSED = "deployed-start-refused"
    DEPLOYED_START_FAILED = "deployed-start-failed"
    STARTED = "started"


class ActivationRetry(str, Enum):
    """The exact safe retry scope after an activation result."""

    NONE = "none"
    ACTIVATION = "activation"
    IMMEDIATE_START = "immediate-start"


class ActivationRefusal(str, Enum):
    """Fixed reasons that can refuse a realtime immediate start."""

    ACTIVE_DAY = "active-day"
    ACTIVE_WINDOW = "active-window"


@dataclass(frozen=True, slots=True)
class OperationSpec:
    """One approved in-process CLI operation."""

    key: str
    label: str
    argv: tuple[str, ...]
    impact: str
    risk: OperationRisk
    confirmation_required: bool
    result_operation: UiOperation
    area: OperationArea = OperationArea.OPERATIONS
    executor: OperationExecutor = OperationExecutor.CLI


@dataclass(frozen=True, slots=True)
class ActivationDecision:
    """A fixed privileged action sequence or a safe refusal."""

    allowed: bool
    argv: tuple[str, ...]
    reason: str
    refusal: ActivationRefusal | None = None


@dataclass(frozen=True, slots=True)
class ActivationResult:
    """Typed activation outcome with no child-process output."""

    outcome: ActivationOutcome
    retry: ActivationRetry
    refusal: ActivationRefusal | None = None

    @property
    def succeeded(self) -> bool:
        """Whether every requested deployment/start action completed."""
        return self.outcome in {ActivationOutcome.DEPLOYED, ActivationOutcome.STARTED}


OPERATION_REGISTRY: Mapping[str, OperationSpec] = MappingProxyType(
    {
        "status": OperationSpec(
            "status",
            "Run status",
            ("status", *_CONFIG_ARGUMENTS),
            "Reads current state and manifest metadata.",
            OperationRisk.READ_ONLY,
            False,
            UiOperation.STATUS,
        ),
        "validate": OperationSpec(
            "validate",
            "Run validate",
            ("validate", *_CONFIG_ARGUMENTS),
            "Validates configuration and local runtime readiness.",
            OperationRisk.READ_ONLY,
            False,
            UiOperation.VALIDATE,
        ),
        "probe-delivery": OperationSpec(
            "probe-delivery",
            "Run delivery probe",
            ("probe-delivery", *_CONFIG_ARGUMENTS),
            "Sends a delivery probe to the configured destination.",
            OperationRisk.EXTERNAL_DELIVERY,
            False,
            UiOperation.PROBE_DELIVERY,
        ),
        "run-dry": OperationSpec(
            "run-dry",
            "Start dry batch run",
            ("run", *_CONFIG_ARGUMENTS, "--dry-run"),
            "Analyzes available messages without delivery or checkpoint movement.",
            OperationRisk.READ_ONLY,
            False,
            UiOperation.RUN,
        ),
        "run": OperationSpec(
            "run",
            "Start batch run",
            ("run", *_CONFIG_ARGUMENTS),
            "May deliver a report and move the committed checkpoint.",
            OperationRisk.CHECKPOINT_CHANGE,
            True,
            UiOperation.RUN,
        ),
        "bootstrap": OperationSpec(
            "bootstrap",
            "Run bootstrap",
            ("bootstrap", *_CONFIG_ARGUMENTS),
            "Moves the checkpoint past the current backlog without analysis.",
            OperationRisk.CHECKPOINT_CHANGE,
            True,
            UiOperation.BOOTSTRAP,
        ),
        "sync": OperationSpec(
            "sync",
            "Apply deployment",
            (*_PRIVILEGED_PREFIX, "sync"),
            "Applies the validated deployment plan for all enabled profiles.",
            OperationRisk.CHECKPOINT_CHANGE,
            True,
            UiOperation.SYNC,
            OperationArea.OPERATIONS,
            OperationExecutor.SCRIPT,
        ),
        "reset-checkpoint": OperationSpec(
            "reset-checkpoint",
            "Reset checkpoint to latest unread",
            (*_PRIVILEGED_PREFIX, "reset-checkpoint"),
            "Moves checkpoint forward to the newest unread message on the source channel, skipping accumulated backlog.",
            OperationRisk.CHECKPOINT_CHANGE,
            True,
            UiOperation.RESET_CHECKPOINT,
            OperationArea.OPERATIONS,
            OperationExecutor.SCRIPT,
        ),
        "analyze-recent": OperationSpec(
            "analyze-recent",
            "Analyze recent messages",
            (
                sys.executable,
                "scripts/analyze_recent_mti.py",
                "--config",
                "config/production.toml",
                "--env-file",
                ".env",
                "--limit",
                "50",
                "--output",
                "recent-analysis.md",
            ),
            "Reads a fixed recent sample and writes one fixed local analysis artifact.",
            OperationRisk.LOCAL_ARTIFACT,
            True,
            UiOperation.ANALYZE_RECENT,
            OperationArea.MAINTENANCE,
            OperationExecutor.SCRIPT,
        ),
        "export-unread": OperationSpec(
            "export-unread",
            "Export unread messages",
            (
                sys.executable,
                "scripts/export_unread_mti.py",
                "--config",
                "config/production.toml",
                "--env-file",
                ".env",
                "--output",
                "unread-export.md",
            ),
            "Reads unread messages and writes one fixed local export artifact.",
            OperationRisk.LOCAL_ARTIFACT,
            True,
            UiOperation.EXPORT_UNREAD,
            OperationArea.MAINTENANCE,
            OperationExecutor.SCRIPT,
        ),
        "readiness-full": OperationSpec(
            "readiness-full",
            "Run full readiness checks",
            (
                sys.executable,
                "scripts/check_production_readiness.py",
                "full",
                "--config",
                "config/production.toml",
            ),
            "Checks local and runtime readiness without delivering a report.",
            OperationRisk.READ_ONLY,
            False,
            UiOperation.READINESS,
            OperationArea.MAINTENANCE,
            OperationExecutor.SCRIPT,
        ),
        "job-progress": OperationSpec(
            "job-progress",
            "Check current job progress",
            (sys.executable, "scripts/check_job_progress.py"),
            "Reads one current pipeline progress snapshot without changing state.",
            OperationRisk.READ_ONLY,
            False,
            UiOperation.JOB_PROGRESS,
            OperationArea.OPERATIONS,
            OperationExecutor.SCRIPT,
        ),
        "quality": OperationSpec(
            "quality",
            "Run development quality gate",
            (sys.executable, "scripts/validate_quality.py"),
            "Runs the fixed repository lint, format, type, and test checks.",
            OperationRisk.READ_ONLY,
            False,
            UiOperation.QUALITY,
            OperationArea.MAINTENANCE,
            OperationExecutor.SCRIPT,
        ),
    }
)

_ALLOWED_ACTIVATION_VECTORS = frozenset(
    {
        ("sync",),
        ("sync", "start-triggered"),
        ("sync", "start-realtime"),
    }
)


def operation_spec(key: str) -> OperationSpec:
    """Resolve one operation without accepting caller-supplied arguments."""
    try:
        spec = OPERATION_REGISTRY[key]
    except KeyError as error:
        raise ValueError("unsupported admin operation") from error
    if os.environ.get("MBI_LOCAL_MANUAL_ONLY") == "1" and spec.executor is not OperationExecutor.CLI:
        raise ValueError("operation is unavailable in manual-only mode")
    return spec


def operation_keys(area: OperationArea) -> tuple[str, ...]:
    """Return registry keys approved for exactly one page area."""
    if not isinstance(area, OperationArea):
        raise ValueError("unsupported operation area")
    return tuple(
        key
        for key, spec in OPERATION_REGISTRY.items()
        if spec.area is area
        and not (os.environ.get("MBI_LOCAL_MANUAL_ONLY") == "1" and spec.executor is not OperationExecutor.CLI)
    )


def run_registered_operation(key: str, *, confirmed: bool = False) -> UiResult:
    """Run exactly one registered CLI vector after its configured guard."""
    spec = operation_spec(key)
    if spec.confirmation_required and not confirmed:
        raise ValueError("confirmation is required")
    if spec.executor is OperationExecutor.CLI:
        return run_cli(spec.argv)
    completed = subprocess.run(
        spec.argv,
        cwd=_PROJECT_ROOT,
        shell=False,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return UiResult(spec.result_operation, succeeded=(completed.returncode == 0))


def execute_registered_operation(checkout: Path, key: str, *, confirmed: bool = False) -> UiResult:
    """Run and audit one registry operation without retaining failure details."""
    spec = operation_spec(key)
    if spec.confirmation_required and not confirmed:
        raise ValueError("confirmation is required")
    append_audit_event(checkout, _audit_event(f"operation-{spec.key}-intent"))
    try:
        result = run_registered_operation(key, confirmed=confirmed)
    except Exception:
        result = UiResult(spec.result_operation, succeeded=False)
    append_audit_event(
        checkout,
        _audit_event(f"operation-{spec.key}-{'succeeded' if result.succeeded else 'failed'}"),
    )
    return result


def activation_command(
    config: ProductionConfig,
    activation: ActivationMode,
    clock: Clock = _system_clock,
) -> ActivationDecision:
    """Choose fixed deployment actions from typed mode and server-local time."""
    if not isinstance(activation, ActivationMode):
        raise ValueError("unsupported activation mode")
    plan = SystemdCompiler().compile(config)
    profile_id = getattr(getattr(config, "metadata", None), "id", "mti")
    p = f"mbi-{profile_id}"
    if config.service.mode == "triggered":
        if plan.start != (f"{p}.timer",):
            return ActivationDecision(False, (), "compiled triggered plan is unavailable")
        actions = (
            ("sync",)
            if activation is ActivationMode.SCHEDULED
            else (
                "sync",
                "start-triggered",
            )
        )
        return ActivationDecision(True, actions, "activation is allowed")

    realtime_service = f"{p}-realtime.service"
    realtime_start_timer = f"{p}-realtime-start.timer"
    if realtime_service in plan.start or realtime_start_timer not in plan.start:
        return ActivationDecision(False, (), "compiled realtime plan is unavailable")
    if activation is ActivationMode.SCHEDULED:
        return ActivationDecision(True, ("sync",), "activation is allowed")

    local_now = _local_now(config, clock)
    if local_now.weekday() not in config.service.active_days:
        return ActivationDecision(
            False,
            (),
            "realtime immediate start is outside an active day",
            ActivationRefusal.ACTIVE_DAY,
        )
    window = config.service.realtime
    if not window.active_start <= local_now.time() <= window.active_end:
        return ActivationDecision(
            False,
            (),
            "realtime immediate start is outside the active window",
            ActivationRefusal.ACTIVE_WINDOW,
        )
    return ActivationDecision(True, ("sync", "start-realtime"), "activation is allowed")


def run_activation(
    config: ProductionConfig,
    decision: ActivationDecision,
    *,
    clock: Clock = _system_clock,
) -> ActivationResult:
    """Execute one approved activation sequence, stopping at the first failure."""
    if not decision.allowed or decision.argv not in _ALLOWED_ACTIVATION_VECTORS:
        return ActivationResult(
            ActivationOutcome.REFUSED,
            ActivationRetry.ACTIVATION,
            decision.refusal,
        )
    for action in decision.argv:
        if action == "start-realtime":
            try:
                refreshed = activation_command(config, ActivationMode.IMMEDIATE, clock)
            except Exception:
                return ActivationResult(
                    ActivationOutcome.DEPLOYED_START_FAILED,
                    ActivationRetry.IMMEDIATE_START,
                )
            if not refreshed.allowed:
                return ActivationResult(
                    ActivationOutcome.DEPLOYED_START_REFUSED,
                    ActivationRetry.IMMEDIATE_START,
                    refreshed.refusal,
                )
        try:
            completed = subprocess.run(
                (*_PRIVILEGED_PREFIX, action),
                shell=False,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            return _failed_action_result(action)
        if completed.returncode != 0:
            return _failed_action_result(action)
    if len(decision.argv) == 1:
        return ActivationResult(ActivationOutcome.DEPLOYED, ActivationRetry.NONE)
    return ActivationResult(ActivationOutcome.STARTED, ActivationRetry.NONE)


def activate_config_change(
    checkout: Path,
    change: ConfigChange,
    config: ProductionConfig,
    activation: ActivationMode,
    *,
    clock: Clock = _system_clock,
) -> ActivationResult:
    """Activate only the exact typed configuration committed by Task 2."""
    if change.bundle_hash != config.bundle_hash:
        raise ValueError("committed configuration does not match")
    if not isinstance(activation, ActivationMode):
        raise ValueError("unsupported activation mode")
    append_audit_event(
        checkout,
        _audit_event(f"activation-{config.service.mode}-{activation.value}-intent", change),
    )
    try:
        decision = activation_command(config, activation, clock)
        result = run_activation(config, decision, clock=clock)
    except Exception:
        result = ActivationResult(
            ActivationOutcome.DEPLOYMENT_FAILED,
            ActivationRetry.ACTIVATION,
        )
    append_audit_event(
        checkout,
        _audit_event(
            "activation-"
            f"{config.service.mode}-{activation.value}-"
            f"{_activation_audit_outcome(result)}",
            change,
        ),
    )
    return result


def _local_now(config: ProductionConfig, clock: Clock) -> datetime:
    current = clock(config.service.timezone)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("activation clock must return a timezone-aware datetime")
    return current.astimezone(config.service.timezone)


def _failed_action_result(action: str) -> ActivationResult:
    if action == "sync":
        return ActivationResult(ActivationOutcome.DEPLOYMENT_FAILED, ActivationRetry.ACTIVATION)
    return ActivationResult(
        ActivationOutcome.DEPLOYED_START_FAILED,
        ActivationRetry.IMMEDIATE_START,
    )


def _activation_audit_outcome(result: ActivationResult) -> str:
    outcome = result.outcome.value
    if result.refusal is ActivationRefusal.ACTIVE_DAY:
        outcome = f"{outcome}-day"
    elif result.refusal is ActivationRefusal.ACTIVE_WINDOW:
        outcome = f"{outcome}-window"
    if result.retry is not ActivationRetry.NONE:
        return f"{outcome}-retry-{result.retry.value}"
    return outcome


def _audit_event(action: str, change: ConfigChange | None = None) -> AuditEvent:
    return AuditEvent(
        action=action,
        timestamp=datetime.now(UTC).isoformat(timespec="seconds"),
        member="" if change is None else change.member,
        commit="" if change is None else change.commit,
        bundle_hash="" if change is None else change.bundle_hash,
    )


__all__ = [
    "ActivationDecision",
    "ActivationMode",
    "ActivationOutcome",
    "ActivationRefusal",
    "ActivationResult",
    "ActivationRetry",
    "Clock",
    "OPERATION_REGISTRY",
    "OperationArea",
    "OperationExecutor",
    "OperationRisk",
    "OperationSpec",
    "activate_config_change",
    "activation_command",
    "execute_registered_operation",
    "operation_keys",
    "operation_spec",
    "run_activation",
    "run_registered_operation",
]
