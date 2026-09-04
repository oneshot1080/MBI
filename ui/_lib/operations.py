"""Closed operation registry and mode-aware activation decisions."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime, time
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from mti_digest.configuration.models import ProductionConfig
from mti_digest.deployment.systemd_compiler import SystemdCompiler
from ui._lib.audit import AuditEvent, append_audit_event
from ui._lib.checkout import ConfigChange
from ui._lib.cli_runner import run_cli
from ui._lib.contracts import UiOperation, UiResult

_CONFIG_ARGUMENTS = ("--config", "config/production.toml")
_PRIVILEGED_PREFIX = (
    "/usr/bin/sudo",
    "--non-interactive",
    "/usr/local/libexec/mti-admin-privileged",
)


class OperationRisk(str, Enum):
    """Fixed operator-facing risk categories."""

    READ_ONLY = "read-only"
    EXTERNAL_DELIVERY = "external-delivery"
    CHECKPOINT_CHANGE = "checkpoint-change"


class ActivationMode(str, Enum):
    """When a committed configuration should activate its service."""

    SCHEDULED = "scheduled"
    IMMEDIATE = "immediate"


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


@dataclass(frozen=True, slots=True)
class ActivationDecision:
    """A fixed privileged action sequence or a safe refusal."""

    allowed: bool
    argv: tuple[str, ...]
    reason: str


@dataclass(frozen=True, slots=True)
class ActivationResult:
    """Typed activation outcome with no child-process output."""

    succeeded: bool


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
        return OPERATION_REGISTRY[key]
    except KeyError as error:
        raise ValueError("unsupported admin operation") from error


def run_registered_operation(key: str, *, confirmed: bool = False) -> UiResult:
    """Run exactly one registered CLI vector after its configured guard."""
    spec = operation_spec(key)
    if spec.confirmation_required and not confirmed:
        raise ValueError("confirmation is required")
    return run_cli(spec.argv)


def execute_registered_operation(checkout: Path, key: str, *, confirmed: bool = False) -> UiResult:
    """Run and audit one registry operation without retaining failure details."""
    spec = operation_spec(key)
    try:
        result = run_registered_operation(key, confirmed=confirmed)
    except ValueError:
        raise
    except Exception:
        result = UiResult(spec.result_operation, succeeded=False)
    append_audit_event(
        checkout,
        _audit_event(f"operation-{spec.key}-{'succeeded' if result.succeeded else 'failed'}"),
    )
    return result


def activation_command(
    config: ProductionConfig, activation: ActivationMode, current_time: time
) -> ActivationDecision:
    """Choose fixed deployment actions from typed mode and server-local time."""
    if not isinstance(activation, ActivationMode):
        raise ValueError("unsupported activation mode")
    plan = SystemdCompiler().compile(config)
    if config.service.mode == "triggered":
        if plan.start != ("mti-digest.timer",):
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

    realtime_service = "mti-digest-realtime.service"
    realtime_start_timer = "mti-digest-realtime-start.timer"
    if realtime_service in plan.start or realtime_start_timer not in plan.start:
        return ActivationDecision(False, (), "compiled realtime plan is unavailable")
    if activation is ActivationMode.SCHEDULED:
        return ActivationDecision(True, ("sync",), "activation is allowed")

    window = config.service.realtime
    if not window.active_start <= current_time <= window.active_end:
        return ActivationDecision(
            False, (), "realtime immediate start is outside the active window"
        )
    return ActivationDecision(True, ("sync", "start-realtime"), "activation is allowed")


def run_activation(decision: ActivationDecision) -> ActivationResult:
    """Execute one approved activation sequence, stopping at the first failure."""
    if not decision.allowed or decision.argv not in _ALLOWED_ACTIVATION_VECTORS:
        return ActivationResult(False)
    for action in decision.argv:
        try:
            completed = subprocess.run(
                (*_PRIVILEGED_PREFIX, action),
                shell=False,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            return ActivationResult(False)
        if completed.returncode != 0:
            return ActivationResult(False)
    return ActivationResult(True)


def activate_config_change(
    checkout: Path,
    change: ConfigChange,
    config: ProductionConfig,
    activation: ActivationMode,
    current_time: time,
) -> ActivationResult:
    """Activate only the exact typed configuration committed by Task 2."""
    if change.bundle_hash != config.bundle_hash:
        raise ValueError("committed configuration does not match")
    result = run_activation(activation_command(config, activation, current_time))
    append_audit_event(
        checkout,
        _audit_event(
            "activation-"
            f"{config.service.mode}-{activation.value}-"
            f"{'succeeded' if result.succeeded else 'failed'}",
            change,
        ),
    )
    return result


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
    "ActivationResult",
    "OPERATION_REGISTRY",
    "OperationRisk",
    "OperationSpec",
    "activate_config_change",
    "activation_command",
    "execute_registered_operation",
    "operation_spec",
    "run_activation",
    "run_registered_operation",
]
