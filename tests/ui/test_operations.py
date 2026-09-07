"""Tests for the closed admin operation and activation boundary."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import pytest

from mbi.configuration.loader import load_production_config
from mbi.configuration.models import ProductionConfig
from mbi_api.executor import build_operation_argv
from ui._lib import operations
from ui._lib.checkout import ConfigChange
from ui._lib.contracts import UiOperation, UiResult
from ui._lib.operations import (
    ActivationMode,
    OperationArea,
    OperationRisk,
    activate_config_change,
    activation_command,
    execute_registered_operation,
    operation_keys,
    operation_spec,
    run_activation,
    run_registered_operation,
)

_ROOT = Path(__file__).resolve().parents[2]
_ENVIRON = {
    "MTI_API_ID": "123456",
    "MTI_API_HASH": "test-api-hash",
    "MTI_SOURCE_SESSION": "/var/lib/mti-digest/session",
    "MTI_SOURCE_CHANNEL": "test-source",
    "MTI_BOT_TOKEN": "test-bot-token",
    "MTI_DESTINATION_CHAT": "123456",
    "MTI_CODEX_BIN": "/usr/local/bin/codex",
}


def _config(mode: str) -> ProductionConfig:
    config = load_production_config(_ROOT / "config" / "production.toml", _ENVIRON)
    return replace(config, service=replace(config.service, mode=mode))  # type: ignore[arg-type]


def _clock_at(value: time) -> operations.Clock:
    return lambda zone: datetime.combine(date(2026, 9, 4), value, tzinfo=zone)


def test_registry_preserves_only_current_operations_with_risk_metadata() -> None:
    assert operation_keys(OperationArea.OPERATIONS) == (
        "status",
        "validate",
        "probe-delivery",
        "run-dry",
        "run",
        "bootstrap",
        "sync",
        "reset-checkpoint",
        "job-progress",
    )
    assert operation_spec("status").risk is OperationRisk.READ_ONLY
    assert operation_spec("run").confirmation_required is True
    assert operation_spec("bootstrap").confirmation_required is True
    assert operation_spec("reset-checkpoint").confirmation_required is True
    assert operation_spec("reset-checkpoint").risk is OperationRisk.CHECKPOINT_CHANGE


def test_registry_rejects_unknown_operation() -> None:
    with pytest.raises(ValueError, match="unsupported admin operation"):
        operation_spec("custom-command")


def test_sync_operation_uses_fixed_privileged_vector_without_profile_argument() -> None:
    spec = operation_spec("sync")

    assert spec.confirmation_required is True
    assert spec.argv[-1] == "sync"
    assert build_operation_argv(spec, "alpha") == list(spec.argv)


def test_registered_operation_requires_configured_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = False

    def fake_run_cli(_argv: tuple[str, ...]) -> object:
        nonlocal called
        called = True
        return object()

    monkeypatch.setattr(operations, "run_cli", fake_run_cli)

    with pytest.raises(ValueError, match="confirmation is required"):
        run_registered_operation("run", confirmed=False)

    assert called is False


def test_registered_operation_uses_only_the_registry_vector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[tuple[str, ...]] = []

    def fake_run_cli(argv: tuple[str, ...]) -> object:
        captured.append(argv)
        return object()

    monkeypatch.setattr(operations, "run_cli", fake_run_cli)

    result = run_registered_operation("run-dry")

    assert captured == [("run", "--config", "config/production.toml", "--dry-run")]
    assert result is not None


@pytest.mark.parametrize("mode", ["triggered", "realtime"])
def test_scheduled_activation_only_syncs_compiler_owned_plan(mode: str) -> None:
    decision = activation_command(_config(mode), ActivationMode.SCHEDULED)

    assert decision.allowed is True
    assert decision.argv == ("sync",)


def test_triggered_immediate_syncs_then_starts_one_batch() -> None:
    decision = activation_command(_config("triggered"), ActivationMode.IMMEDIATE)

    assert decision.allowed is True
    assert decision.argv == ("sync", "start-triggered")


@pytest.mark.parametrize("current", [time(8, 0), time(19, 0)])
def test_realtime_immediate_allows_equality_at_active_window_bounds(current: time) -> None:
    decision = activation_command(_config("realtime"), ActivationMode.IMMEDIATE, _clock_at(current))

    assert decision.allowed is True
    assert decision.argv == ("sync", "start-realtime")


@pytest.mark.parametrize("current", [time(7, 59), time(19, 1), time(21, 0)])
def test_realtime_immediate_refuses_outside_active_window(current: time) -> None:
    decision = activation_command(_config("realtime"), ActivationMode.IMMEDIATE, _clock_at(current))

    assert decision.allowed is False
    assert decision.argv == ()
    assert "active window" in decision.reason


def test_activation_command_rejects_an_untyped_activation_choice() -> None:
    with pytest.raises(ValueError, match="unsupported activation mode"):
        activation_command(_config("triggered"), "immediate")  # type: ignore[arg-type]


def test_activation_runner_preserves_sync_before_start_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[str, ...], dict[str, Any]]] = []

    class Completed:
        returncode = 0

    def fake_run(argv: tuple[str, ...], **kwargs: Any) -> Completed:
        calls.append((argv, kwargs))
        return Completed()

    monkeypatch.setattr(operations.subprocess, "run", fake_run)
    config = _config("triggered")
    decision = activation_command(config, ActivationMode.IMMEDIATE)

    result = run_activation(config, decision)

    assert result.succeeded is True
    assert [call[0][-1] for call in calls] == ["sync", "start-triggered"]
    assert all(call[1]["shell"] is False for call in calls)
    assert all(call[1]["check"] is False for call in calls)


def test_activation_runner_stops_when_sync_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Completed:
        returncode = 1

    def fake_run(argv: tuple[str, ...], **_kwargs: Any) -> Completed:
        calls.append(argv[-1])
        return Completed()

    monkeypatch.setattr(operations.subprocess, "run", fake_run)
    config = _config("realtime")
    clock = _clock_at(time(9, 0))
    decision = activation_command(config, ActivationMode.IMMEDIATE, clock)

    result = run_activation(config, decision, clock=clock)

    assert result.succeeded is False
    assert calls == ["sync"]


def test_disallowed_activation_never_starts_a_process(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_run(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("a refused activation must not start a process")

    monkeypatch.setattr(operations.subprocess, "run", fail_run)
    config = _config("realtime")
    decision = activation_command(config, ActivationMode.IMMEDIATE, _clock_at(time(21, 0)))

    result = run_activation(config, decision)

    assert result.succeeded is False


def test_activation_runner_hides_process_start_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_run(*_args: object, **_kwargs: object) -> object:
        raise OSError("secret path C:/private/wrapper")

    monkeypatch.setattr(operations.subprocess, "run", fail_run)
    config = _config("triggered")
    decision = activation_command(config, ActivationMode.SCHEDULED)

    result = run_activation(config, decision)

    assert result.succeeded is False
    assert not hasattr(result, "error")


def test_config_activation_rejects_a_bundle_hash_mismatch_before_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config("triggered")
    change = ConfigChange("service.toml", "a" * 40, "different-hash")

    def fail_run(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("mismatched configuration reached subprocess")

    monkeypatch.setattr(operations.subprocess, "run", fail_run)

    with pytest.raises(ValueError, match="committed configuration does not match"):
        activate_config_change(
            tmp_path,
            change,
            config,
            ActivationMode.SCHEDULED,
        )

    assert not (tmp_path / "admin-audit.jsonl").exists()


def test_config_activation_uses_selected_mode_and_audits_fixed_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config("realtime")
    change = ConfigChange("service.toml", "a" * 40, config.bundle_hash)
    actions: list[str] = []

    class Completed:
        returncode = 0

    def fake_run(argv: tuple[str, ...], **_kwargs: Any) -> Completed:
        actions.append(argv[-1])
        return Completed()

    monkeypatch.setattr(operations.subprocess, "run", fake_run)

    result = activate_config_change(
        tmp_path,
        change,
        config,
        ActivationMode.IMMEDIATE,
        clock=_clock_at(time(8, 0)),
    )

    assert result.succeeded is True
    assert actions == ["sync", "start-realtime"]
    audit = (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8")
    assert '"action": "activation-realtime-immediate-intent"' in audit
    assert '"action": "activation-realtime-immediate-started"' in audit
    assert "start-realtime" not in audit


def test_registered_operation_appends_only_fixed_audit_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        operations,
        "run_cli",
        lambda _argv: UiResult(UiOperation.STATUS, succeeded=False),
    )

    result = execute_registered_operation(tmp_path, "status")

    assert result == UiResult(UiOperation.STATUS, succeeded=False)
    audit = (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8")
    assert '"action": "operation-status-failed"' in audit
    assert "stdout" not in audit
    assert "stderr" not in audit


def test_registered_operation_hides_unexpected_errors_and_audits_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_cli(_argv: tuple[str, ...]) -> UiResult:
        raise OSError("secret path C:/private/config")

    monkeypatch.setattr(operations, "run_cli", fail_cli)

    result = execute_registered_operation(tmp_path, "validate")

    assert result == UiResult(UiOperation.VALIDATE, succeeded=False)
    audit = (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8")
    assert "secret path" not in audit
    assert "C:/private" not in audit
