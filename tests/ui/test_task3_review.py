"""Regression tests for the Task 3 review findings."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from mti_digest.configuration import loader as config_loader
from mti_digest.configuration.loader import load_production_config
from mti_digest.configuration.models import ProductionConfig
from ui._lib import checkout as checkout_lib
from ui._lib import operations
from ui._lib.checkout import ConfigChange
from ui._lib.contracts import UiOperation, UiResult
from ui._lib.operations import (
    ActivationMode,
    ActivationOutcome,
    ActivationResult,
    ActivationRetry,
    OperationArea,
    activate_config_change,
    activation_command,
    execute_registered_operation,
    operation_keys,
    operation_spec,
)

_ROOT = Path(__file__).resolve().parents[2]
_ENTRY = str(_ROOT / "ui" / "streamlit_app.py")
_ENVIRON = {
    "MTI_API_ID": "123456",
    "MTI_API_HASH": "test-api-hash",
    "MTI_SOURCE_SESSION": "/var/lib/mti-digest/session",
    "MTI_SOURCE_CHANNEL": "test-source",
    "MTI_BOT_TOKEN": "test-bot-token",
    "MTI_DESTINATION_CHAT": "123456",
    "MTI_CODEX_BIN": "/usr/local/bin/codex",
}


def _config(mode: str = "realtime") -> ProductionConfig:
    config = load_production_config(_ROOT / "config" / "production.toml", _ENVIRON)
    return replace(config, service=replace(config.service, mode=mode))  # type: ignore[arg-type]


def _clock(*values: datetime) -> tuple[operations.Clock, list[str]]:
    remaining = iter(values)
    zones: list[str] = []

    def current(zone: Any) -> datetime:
        zones.append(zone.key)
        return next(remaining).astimezone(zone)

    return current, zones


@pytest.mark.parametrize("hour", [8, 19])
def test_realtime_window_includes_start_and_end_in_configured_timezone(hour: int) -> None:
    config = _config()
    clock, zones = _clock(datetime(2026, 9, 4, hour, tzinfo=config.service.timezone))

    decision = activation_command(config, ActivationMode.IMMEDIATE, clock)

    assert decision.allowed is True
    assert zones == ["Asia/Ho_Chi_Minh"]


def test_realtime_guard_derives_local_day_and_time_from_configured_timezone() -> None:
    config = _config()
    clock, zones = _clock(datetime(2026, 9, 4, 1, tzinfo=UTC))

    decision = activation_command(config, ActivationMode.IMMEDIATE, clock)

    assert decision.allowed is True
    assert zones == [config.service.timezone.key]


def test_realtime_guard_refuses_in_window_time_on_inactive_day() -> None:
    config = _config()
    clock, _zones = _clock(datetime(2026, 9, 5, 9, tzinfo=config.service.timezone))

    decision = activation_command(config, ActivationMode.IMMEDIATE, clock)

    assert decision.allowed is False
    assert "active day" in decision.reason


@pytest.mark.parametrize(
    ("after_sync", "reason"),
    [
        (datetime(2026, 9, 4, 19, 1), "window"),
        (datetime(2026, 9, 5, 9, 0), "day"),
    ],
)
def test_realtime_immediate_rechecks_guard_after_sync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    after_sync: datetime,
    reason: str,
) -> None:
    config = _config()
    before_sync = datetime(2026, 9, 4, 18, 59, tzinfo=config.service.timezone)
    after_sync = after_sync.replace(tzinfo=config.service.timezone)
    clock, _zones = _clock(before_sync, after_sync)
    actions: list[str] = []

    class Completed:
        returncode = 0

    def fake_run(argv: tuple[str, ...], **_kwargs: Any) -> Completed:
        actions.append(argv[-1])
        return Completed()

    monkeypatch.setattr(operations.subprocess, "run", fake_run)
    change = ConfigChange("service.toml", "a" * 40, config.bundle_hash)

    result = activate_config_change(tmp_path, change, config, ActivationMode.IMMEDIATE, clock=clock)

    assert result.outcome is ActivationOutcome.DEPLOYED_START_REFUSED
    assert result.retry is ActivationRetry.IMMEDIATE_START
    assert actions == ["sync"]
    audit = (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8")
    assert (
        f'"action": "activation-realtime-immediate-deployed-start-refused-{reason}-'
        'retry-immediate-start"' in audit
    )


def test_immediate_start_failure_preserves_deployed_state_and_retry_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config("triggered")
    actions: list[str] = []

    class Completed:
        def __init__(self, returncode: int) -> None:
            self.returncode = returncode

    def fake_run(argv: tuple[str, ...], **_kwargs: Any) -> Completed:
        actions.append(argv[-1])
        return Completed(0 if argv[-1] == "sync" else 1)

    monkeypatch.setattr(operations.subprocess, "run", fake_run)
    change = ConfigChange("service.toml", "a" * 40, config.bundle_hash)

    result = activate_config_change(tmp_path, change, config, ActivationMode.IMMEDIATE)

    assert result == ActivationResult(
        ActivationOutcome.DEPLOYED_START_FAILED,
        ActivationRetry.IMMEDIATE_START,
    )
    assert actions == ["sync", "start-triggered"]
    audit = (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8")
    assert (
        '"action": "activation-triggered-immediate-deployed-start-failed-'
        'retry-immediate-start"' in audit
    )
    assert "stdout" not in audit
    assert "stderr" not in audit


def test_operation_intent_failure_prevents_every_side_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        operations,
        "append_audit_event",
        lambda *_args: (_ for _ in ()).throw(OSError("audit unavailable")),
    )
    monkeypatch.setattr(
        operations,
        "run_cli",
        lambda *_args: (_ for _ in ()).throw(AssertionError("operation executed")),
    )

    with pytest.raises(OSError, match="audit unavailable"):
        execute_registered_operation(tmp_path, "status")


def test_activation_intent_failure_prevents_every_side_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config("triggered")
    change = ConfigChange("service.toml", "a" * 40, config.bundle_hash)
    monkeypatch.setattr(
        operations,
        "append_audit_event",
        lambda *_args: (_ for _ in ()).throw(OSError("audit unavailable")),
    )
    monkeypatch.setattr(
        operations.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("activation executed")),
    )

    with pytest.raises(OSError, match="audit unavailable"):
        activate_config_change(tmp_path, change, config, ActivationMode.SCHEDULED)


def test_activation_decision_failure_has_fixed_completion_without_side_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config("realtime")
    change = ConfigChange("service.toml", "a" * 40, config.bundle_hash)
    monkeypatch.setattr(
        operations.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("activation executed")),
    )

    result = activate_config_change(
        tmp_path,
        change,
        config,
        ActivationMode.IMMEDIATE,
        clock=lambda _zone: (_ for _ in ()).throw(ValueError("clock detail")),
    )

    assert result == ActivationResult(
        ActivationOutcome.DEPLOYMENT_FAILED,
        ActivationRetry.ACTIVATION,
    )
    audit = (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8")
    assert '"action": "activation-realtime-immediate-intent"' in audit
    assert '"action": "activation-realtime-immediate-deployment-failed-retry-activation"' in audit
    assert "clock detail" not in audit


def test_completion_audit_failure_leaves_durable_operation_intent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_append = operations.append_audit_event
    appends = 0

    def fail_completion(checkout: Path, event: Any) -> None:
        nonlocal appends
        appends += 1
        if appends == 2:
            raise OSError("completion unavailable")
        original_append(checkout, event)

    monkeypatch.setattr(operations, "append_audit_event", fail_completion)
    monkeypatch.setattr(
        operations,
        "run_cli",
        lambda _argv: UiResult(UiOperation.STATUS, succeeded=True),
    )

    with pytest.raises(OSError, match="completion unavailable"):
        execute_registered_operation(tmp_path, "status")

    records = [
        json.loads(line)
        for line in (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [record["action"] for record in records] == ["operation-status-intent"]


def test_operation_value_error_is_audited_as_fixed_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        operations,
        "run_cli",
        lambda _argv: (_ for _ in ()).throw(ValueError("private child detail")),
    )

    result = execute_registered_operation(tmp_path, "status")

    assert result == UiResult(UiOperation.STATUS, succeeded=False)
    audit = (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8")
    assert '"action": "operation-status-intent"' in audit
    assert '"action": "operation-status-failed"' in audit
    assert "private child detail" not in audit


def test_completion_audit_failure_leaves_durable_activation_intent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config("triggered")
    change = ConfigChange("service.toml", "a" * 40, config.bundle_hash)
    original_append = operations.append_audit_event
    appends = 0
    actions: list[str] = []

    def fail_completion(checkout: Path, event: Any) -> None:
        nonlocal appends
        appends += 1
        if appends == 2:
            raise OSError("completion unavailable")
        original_append(checkout, event)

    class Completed:
        returncode = 0

    def fake_run(argv: tuple[str, ...], **_kwargs: Any) -> Completed:
        actions.append(argv[-1])
        return Completed()

    monkeypatch.setattr(operations, "append_audit_event", fail_completion)
    monkeypatch.setattr(operations.subprocess, "run", fake_run)

    with pytest.raises(OSError, match="completion unavailable"):
        activate_config_change(tmp_path, change, config, ActivationMode.SCHEDULED)

    records = [
        json.loads(line)
        for line in (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert actions == ["sync"]
    assert [record["action"] for record in records] == ["activation-triggered-scheduled-intent"]


def test_maintenance_uses_only_fixed_registered_vectors_and_summaries() -> None:
    assert operation_keys(OperationArea.MAINTENANCE) == (
        "analyze-recent",
        "export-unread",
        "readiness-full",
        "quality",
    )
    for key in operation_keys(OperationArea.MAINTENANCE):
        spec = operation_spec(key)
        assert spec.area is OperationArea.MAINTENANCE
        assert spec.argv
        assert spec.impact
        assert isinstance(spec.confirmation_required, bool)
        assert spec.result_operation in {
            UiOperation.ANALYZE_RECENT,
            UiOperation.EXPORT_UNREAD,
            UiOperation.READINESS,
            UiOperation.QUALITY,
        }


def test_maintenance_executes_exact_registry_vector_without_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[tuple[str, ...], dict[str, Any]]] = []

    class Completed:
        returncode = 0

    def fake_run(argv: tuple[str, ...], **kwargs: Any) -> Completed:
        calls.append((argv, kwargs))
        return Completed()

    monkeypatch.setattr(operations.subprocess, "run", fake_run)

    result = execute_registered_operation(tmp_path, "quality")

    assert result == UiResult(UiOperation.QUALITY, succeeded=True)
    assert calls[0][0] == operation_spec("quality").argv
    assert calls[0][1]["shell"] is False
    assert calls[0][1]["stdout"] is operations.subprocess.DEVNULL
    assert calls[0][1]["stderr"] is operations.subprocess.DEVNULL
    records = [
        json.loads(line)["action"]
        for line in (tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert records == ["operation-quality-intent", "operation-quality-succeeded"]


def test_config_page_saves_then_activates_the_newly_loaded_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config("triggered")
    change = ConfigChange("service.toml", "a" * 40, config.bundle_hash)
    captured: list[tuple[ConfigChange, ProductionConfig, ActivationMode]] = []
    monkeypatch.setattr(checkout_lib, "save_config_change", lambda *_args: change)
    monkeypatch.setattr(config_loader, "load_production_config", lambda *_args: config)

    def activate(
        _checkout: Path,
        saved: ConfigChange,
        loaded: ProductionConfig,
        mode: ActivationMode,
        **_kwargs: Any,
    ) -> ActivationResult:
        captured.append((saved, loaded, mode))
        return ActivationResult(ActivationOutcome.STARTED, ActivationRetry.NONE)

    monkeypatch.setattr(operations, "activate_config_change", activate)
    app = AppTest.from_file(_ENTRY, default_timeout=30).run()
    app.switch_page("app_pages/config_bundle.py").run()
    app.selectbox[1].set_value("Immediate").run()
    app.checkbox[0].check().run()
    app.button[1].click().run()

    assert not app.exception
    assert captured == [(change, config, ActivationMode.IMMEDIATE)]
    assert [item.value for item in app.success] == [
        "Configuration change saved.",
        "Configuration deployed and immediate start completed.",
    ]
    rendered = " ".join(item.value for item in (*app.success, *app.error, *app.warning))
    assert change.commit not in rendered
    assert change.bundle_hash not in rendered


def test_config_page_reports_deployed_but_start_failed_with_fixed_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config("triggered")
    change = ConfigChange("service.toml", "a" * 40, config.bundle_hash)
    monkeypatch.setattr(checkout_lib, "save_config_change", lambda *_args: change)
    monkeypatch.setattr(config_loader, "load_production_config", lambda *_args: config)
    monkeypatch.setattr(
        operations,
        "activate_config_change",
        lambda *_args, **_kwargs: ActivationResult(
            ActivationOutcome.DEPLOYED_START_FAILED,
            ActivationRetry.IMMEDIATE_START,
        ),
    )
    app = AppTest.from_file(_ENTRY, default_timeout=30).run()
    app.switch_page("app_pages/config_bundle.py").run()
    app.selectbox[1].set_value("Immediate").run()
    app.checkbox[0].check().run()
    app.button[1].click().run()

    assert not app.exception
    assert [item.value for item in app.success] == ["Configuration change saved."]
    assert [item.value for item in app.error] == [
        "Configuration deployed, but immediate start failed. Retry only the immediate start."
    ]


def test_config_page_preserves_saved_outcome_when_typed_reload_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config("triggered")
    change = ConfigChange("service.toml", "a" * 40, config.bundle_hash)
    monkeypatch.setattr(checkout_lib, "save_config_change", lambda *_args: change)
    monkeypatch.setattr(
        config_loader,
        "load_production_config",
        lambda *_args: (_ for _ in ()).throw(OSError("private config path")),
    )
    monkeypatch.setattr(
        operations,
        "activate_config_change",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("activation executed")),
    )
    app = AppTest.from_file(_ENTRY, default_timeout=30).run()
    app.switch_page("app_pages/config_bundle.py").run()
    app.checkbox[0].check().run()
    app.button[1].click().run()

    assert not app.exception
    assert [item.value for item in app.success] == ["Configuration change saved."]
    assert [item.value for item in app.error] == [
        "Configuration saved, but activation could not be attempted."
    ]
    assert all("private config path" not in item.value for item in app.error)


def test_maintenance_page_exposes_only_registry_selection() -> None:
    app = AppTest.from_file(_ENTRY, default_timeout=30).run()
    app.switch_page("app_pages/maintenance.py").run()

    assert not app.exception
    assert [item.label for item in app.radio] == ["Maintenance operation"]
    assert [item.label for item in app.button] == ["Run selected maintenance"]
    assert not app.text_input
    assert not app.number_input
