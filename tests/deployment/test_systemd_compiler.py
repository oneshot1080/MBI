"""Deployment compiler gates for the typed production bundle."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from mti_digest.configuration import load_production_config
from mti_digest.configuration.models import ProductionConfig
from mti_digest.deployment.systemd_compiler import SystemdCompiler

ROOT = Path(__file__).parents[2]


def _config() -> ProductionConfig:
    return load_production_config(
        Path("config/production.toml"),
        {
            "MTI_API_ID": "1",
            "MTI_API_HASH": "hash",
            "MTI_SOURCE_SESSION": "/var/lib/mti-digest/session",
            "MTI_SOURCE_CHANNEL": "source",
            "MTI_BOT_TOKEN": "token",
            "MTI_DESTINATION_CHAT": "-1",
            "MTI_CODEX_BIN": "/usr/local/bin/codex",
        },
    )


def test_checked_in_units_are_exact_production_compiler_output() -> None:
    plan = SystemdCompiler().compile(_config())
    expected = {unit.name: unit.content for unit in plan.units}
    actual_paths = tuple(
        sorted(
            path
            for path in (ROOT / "systemd").iterdir()
            if path.name not in {"mti-admin.service", "mti-admin.sudoers"}
        )
    )

    assert {path.name for path in actual_paths} == set(expected)
    assert {path.name: path.read_text(encoding="utf-8") for path in actual_paths} == expected


def test_triggered_calendar_honours_days_timezone_bounds_and_interval() -> None:
    config = _config()
    config = replace(config, service=replace(config.service, mode="triggered"))
    timer = next(
        unit.content
        for unit in SystemdCompiler().compile(config).units
        if unit.name.endswith(".timer")
    )
    assert "OnCalendar=Mon..Fri *-*-* 07:00:00 Asia/Ho_Chi_Minh" in timer
    assert "OnCalendar=Mon..Fri *-*-* 18:00:00 Asia/Ho_Chi_Minh" in timer
    assert timer.count("OnCalendar=") == 12


def test_realtime_compilation_emits_start_stop_and_overnight_units() -> None:
    config = _config()
    plan = SystemdCompiler().compile(
        replace(config, service=replace(config.service, mode="realtime"))
    )
    names = {unit.name for unit in plan.units}
    assert {
        "mti-digest-realtime.service",
        "mti-digest-overnight.service",
        "mti-digest-realtime-stop.service",
    } <= names
    realtime = next(
        unit.content for unit in plan.units if unit.name == "mti-digest-realtime.service"
    )
    assert "Restart=on-failure" in realtime
    assert "CODEX_HOME=/var/lib/mti-digest/codex-runtime" in realtime


def test_triggered_plan_exposes_complete_managed_universe_and_controls() -> None:
    config = _config()
    plan = SystemdCompiler().compile(
        replace(config, service=replace(config.service, mode="triggered"))
    )

    assert tuple(unit.name for unit in plan.units) == (
        "mti-digest.service",
        "mti-digest.timer",
    )
    assert plan.managed == (
        "mti-digest.service",
        "mti-digest.timer",
        "mti-digest-realtime.service",
        "mti-digest-overnight.service",
        "mti-digest-overnight.timer",
        "mti-digest-realtime-start.timer",
        "mti-digest-realtime-stop.service",
        "mti-digest-realtime-stop.timer",
    )
    assert plan.enable == ("mti-digest.timer",)
    assert plan.start == ("mti-digest.timer",)


def test_realtime_plan_exposes_complete_managed_universe_and_timer_controls() -> None:
    config = _config()
    plan = SystemdCompiler().compile(
        replace(config, service=replace(config.service, mode="realtime"))
    )

    assert plan.managed == (
        "mti-digest.service",
        "mti-digest.timer",
        "mti-digest-realtime.service",
        "mti-digest-overnight.service",
        "mti-digest-overnight.timer",
        "mti-digest-realtime-start.timer",
        "mti-digest-realtime-stop.service",
        "mti-digest-realtime-stop.timer",
    )
    assert plan.enable == (
        "mti-digest-overnight.timer",
        "mti-digest-realtime-start.timer",
        "mti-digest-realtime-stop.timer",
    )
    assert plan.start == plan.enable


def test_systemd_compiler_supports_channel_profile_prefix() -> None:
    from mti_digest.deployment.models import DeploymentPaths

    paths = DeploymentPaths(unit_prefix="sni-digest", profile_id="sni")
    compiler = SystemdCompiler(paths)
    config = replace(_config(), service=replace(_config().service, mode="triggered"))
    plan = compiler.compile(config)
    assert tuple(unit.name for unit in plan.units) == ("sni-digest.service", "sni-digest.timer")
    service = next(u.content for u in plan.units if u.name == "sni-digest.service")
    assert "Description=sni-digest digest" in service
    assert "--profile sni" in service
    timer = next(u.content for u in plan.units if u.name == "sni-digest.timer")
    assert "Description=sni-digest trigger" in timer
    assert "Unit=sni-digest.service" in timer
