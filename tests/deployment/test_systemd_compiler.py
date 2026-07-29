"""Deployment compiler gates for the typed production bundle."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from mti_digest.configuration import load_production_config
from mti_digest.deployment.systemd_compiler import SystemdCompiler


def _config():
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


def test_triggered_compilation_preserves_service_hardening_and_entrypoint() -> None:
    plan = SystemdCompiler().compile(_config())
    service, timer = plan.units
    assert service.name == "mti-digest.service"
    assert "Type=oneshot" in service.content
    assert "NoNewPrivileges=true" in service.content
    assert "ProtectSystem=strict" in service.content
    assert (
        "-m mti_digest run --config /var/lib/mti-digest/runtime/config/production.toml"
        in service.content
    )
    assert "OnCalendar=Mon..Fri *-*-* 07..18:00:00 Asia/Ho_Chi_Minh" in timer.content
    assert plan.enable == plan.start == ("mti-digest.timer",)


def test_realtime_compilation_emits_start_stop_and_overnight_units() -> None:
    config = _config()
    realtime = replace(config.service, mode="realtime")
    plan = SystemdCompiler().compile(replace(config, service=realtime))
    names = {unit.name for unit in plan.units}
    assert {
        "mti-digest-realtime.service",
        "mti-digest-overnight.service",
        "mti-digest-realtime-stop.service",
    } <= names
    assert "Restart=on-failure" in next(
        unit.content for unit in plan.units if unit.name == "mti-digest-realtime.service"
    )
