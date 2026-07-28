from __future__ import annotations

from dataclasses import replace
from datetime import time
from zoneinfo import ZoneInfo

from mti_digest.configuration.models import ApplicationSettings, ComponentSettings, RealtimeSettings, ServiceSettings, TriggeredSettings
from mti_digest.deployment.systemd_compiler import SystemdCompiler


def _settings(mode: str = "triggered") -> ApplicationSettings:
    return ApplicationSettings(
        1,
        ServiceSettings(
            mode, ZoneInfo("Asia/Ho_Chi_Minh"), (0, 1, 2, 3, 4),
            TriggeredSettings("structured", 60, time(7), time(18), None),
            RealtimeSettings(time(8), time(19), time(7), time(8), "micro_batch", 10),
        ),
        ComponentSettings("telegram", "codex", "telegram", "filesystem"), "a" * 64,
    )


def _unit(plan, name: str) -> str:
    return next(unit.content for unit in plan.units if unit.name == name)


def test_triggered_plan_contains_only_timer_and_service() -> None:
    plan = SystemdCompiler().compile(_settings())

    assert {unit.name for unit in plan.units} == {"mti-digest.service", "mti-digest.timer"}
    assert "Mon..Fri" in _unit(plan, "mti-digest.timer")
    assert "07..18" in _unit(plan, "mti-digest.timer")
    service = _unit(plan, "mti-digest.service")
    for setting in ("User=mti-digest", "Group=mti-digest", "NoNewPrivileges=true", "ProtectSystem=strict"):
        assert setting in service
    assert "production.toml" in service


def test_realtime_plan_contains_approved_daily_transitions() -> None:
    plan = SystemdCompiler().compile(_settings("realtime"))

    assert "07:00:00" in _unit(plan, "mti-digest-overnight.timer")
    assert "08:00:00" in _unit(plan, "mti-digest-realtime-start.timer")
    assert "19:00:00" in _unit(plan, "mti-digest-realtime-stop.timer")
    assert "Mon..Fri" in _unit(plan, "mti-digest-overnight.timer")
    service = _unit(plan, "mti-digest-realtime.service")
    assert "Type=simple" in service
    assert "Restart=on-failure" in service


def test_raw_calendar_is_emitted_verbatim_after_validation() -> None:
    settings = _settings()
    settings = replace(
        settings,
        service=replace(
            settings.service,
            trigger=TriggeredSettings("raw_calendar", None, None, None, "Mon..Fri *-*-* 07..18:00:00"),
        ),
    )

    assert "OnCalendar=Mon..Fri *-*-* 07..18:00:00" in _unit(
        SystemdCompiler().compile(settings), "mti-digest.timer"
    )
