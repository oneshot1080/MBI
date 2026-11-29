"""Deployment compiler tests for profile-first systemd generation."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from mbi.configuration.discovery import load_profile
from mbi.configuration.loader import load_profile_config
from mbi.configuration.models import ProfileConfig
from mbi.deployment.systemd_compiler import SystemdCompiler
from mbi.domain.profile import ProfileMetadata

ROOT = Path(__file__).parents[2]

ENV = {
    "MTI_API_ID": "1",
    "MTI_API_HASH": "hash",
    "MTI_SOURCE_SESSION": "session",
    "MTI_SOURCE_CHANNEL": "source",
    "MTI_BOT_TOKEN": "token",
    "MTI_DESTINATION_CHAT": "-1",
    "MTI_CODEX_BIN": "/usr/local/bin/codex",
    "SNI_API_ID": "1",
    "SNI_API_HASH": "hash",
    "SNI_SOURCE_SESSION": "sni-session",
    "SNI_SOURCE_CHANNEL": "source",
    "SNI_BOT_TOKEN": "token",
    "SNI_DESTINATION_CHAT": "-1",
    "SNI_CODEX_BIN": "/usr/local/bin/codex",
}


def _mti_bundle() -> tuple[ProfileMetadata, ProfileConfig]:
    metadata = load_profile(ROOT / "config/profiles", "mti")
    config = load_profile_config(ROOT / "config/profiles/mti", ENV)
    return metadata, config


def _sni_bundle() -> tuple[ProfileMetadata, ProfileConfig]:
    metadata = load_profile(ROOT / "config/profiles", "sni")
    config = load_profile_config(ROOT / "config/profiles/sni", ENV)
    return metadata, config


def _triggered(config: ProfileConfig) -> ProfileConfig:
    return replace(
        config,
        service=replace(
            config.service,
            mode="triggered",
            active_days=(0, 1, 2, 3, 4),
            realtime=replace(config.service.realtime, continuous=False),
        ),
    )


def test_compiler_generates_profile_scoped_units() -> None:
    compiler = SystemdCompiler()
    metadata = ProfileMetadata(
        id="alpha",
        name="Alpha",
        domain="Intelligence",
        description="Alpha profile",
        enabled=True,
        config_version=1,
    )
    _, mti_config = _mti_bundle()
    mti_config = _triggered(mti_config)
    alpha_config = replace(
        mti_config,
        metadata=metadata,
        service=replace(
            mti_config.service,
            trigger=replace(mti_config.service.trigger, every_minutes=10),
        ),
    )

    plan = compiler.compile_profile(metadata, alpha_config)
    assert tuple(unit.name for unit in plan.units) == ("mbi-alpha.service", "mbi-alpha.timer")
    service = plan.unit("mbi-alpha.service").content
    assert "python -m mbi run --profile alpha" in service
    assert "Environment=HOME=/var/lib/mbi" in service
    assert "Environment=CODEX_HOME=/var/lib/mbi/codex-runtime" in service
    assert "Environment=MBI_ADMIN_STATE_DIR=/var/lib/mbi/admin" in service
    assert "User=mbi" in service
    assert "EnvironmentFile=/etc/mbi/mbi.env" in service
    assert "Environment=MBI_CONFIG_ROOT=/var/lib/mbi/runtime/config/profiles" in service
    assert "Environment=MBI_JOB_TRIGGER=systemd" in service
    assert "Environment=MBI_JOB_UNIT=mbi-alpha.service" in service
    assert "/var/lib/mbi/admin" in service


def test_compiler_grants_write_access_to_profile_telegram_session() -> None:
    compiler = SystemdCompiler()
    metadata, config = _sni_bundle()
    config = _triggered(config)
    config = replace(
        config,
        providers={
            **config.providers,
            "telegram": {
                **config.providers["telegram"],
                "session": "/var/lib/shared/telegram.session",
            },
        },
    )

    service = compiler.compile_profile(metadata, config).unit("mbi-sni.service").content

    assert "/var/lib/shared" in service
    assert "/var/lib/mbi/admin" in service
    assert "/var/lib/mbi/codex-runtime" in service


def test_mti_schedule_generates_twelve_hourly_calendars() -> None:
    compiler = SystemdCompiler()
    metadata, config = _mti_bundle()
    config = _triggered(config)
    plan = compiler.compile_profile(metadata, config)

    timer = plan.unit("mbi-mti.timer").content
    assert timer.count("OnCalendar=") == 12
    assert "OnCalendar=Mon..Fri *-*-* 07:00:00 Asia/Ho_Chi_Minh" in timer
    assert "OnCalendar=Mon..Fri *-*-* 18:00:00 Asia/Ho_Chi_Minh" in timer
    assert "Unit=mbi-mti.service" in timer


def test_sni_schedule_generates_thirty_four_twenty_minute_calendars() -> None:
    from datetime import time

    from mbi.configuration.models import TriggerSchedule

    compiler = SystemdCompiler()
    metadata, config = _sni_bundle()
    config = replace(
        _triggered(config),
        service=replace(
            _triggered(config).service,
            trigger=TriggerSchedule("structured", 20, time(8, 0), time(19, 0), None),
        ),
    )
    plan = compiler.compile_profile(metadata, config)

    timer = plan.unit("mbi-sni.timer").content
    assert timer.count("OnCalendar=") == 34
    assert "OnCalendar=Mon..Fri *-*-* 08:00:00 Asia/Ho_Chi_Minh" in timer
    assert "OnCalendar=Mon..Fri *-*-* 19:00:00 Asia/Ho_Chi_Minh" in timer
    assert "Unit=mbi-sni.service" in timer


def test_realtime_compilation_emits_profile_scoped_units_without_codex_coupling() -> None:
    compiler = SystemdCompiler()
    metadata, config = _mti_bundle()
    realtime_config = replace(
        config,
        service=replace(
            config.service,
            mode="realtime",
            realtime=replace(config.service.realtime, continuous=False),
        ),
    )
    plan = compiler.compile_profile(metadata, realtime_config)

    names = {unit.name for unit in plan.units}
    assert {
        "mbi-mti-realtime.service",
        "mbi-mti-overnight.service",
        "mbi-mti-overnight.timer",
        "mbi-mti-realtime-start.timer",
        "mbi-mti-realtime-stop.service",
        "mbi-mti-realtime-stop.timer",
    } == names

    realtime = plan.unit("mbi-mti-realtime.service").content
    assert "Restart=on-failure" in realtime
    assert "python -m mbi realtime --profile mti" in realtime
    assert "Environment=HOME=/var/lib/mbi" in realtime
    assert "Environment=CODEX_HOME=/var/lib/mbi/codex-runtime" in realtime
    assert "Environment=MBI_JOB_TRIGGER=realtime" in realtime
    assert "Environment=MBI_JOB_UNIT=mbi-mti-realtime.service" in realtime


def test_continuous_realtime_compilation_enables_only_the_listener() -> None:
    compiler = SystemdCompiler()
    metadata, config = _mti_bundle()
    realtime_config = replace(
        config,
        service=replace(
            config.service,
            mode="realtime",
            realtime=replace(config.service.realtime, continuous=True),
        ),
    )

    plan = compiler.compile_profile(metadata, realtime_config)

    assert {unit.name for unit in plan.units} == {"mbi-mti-realtime.service"}
    assert plan.enable == ("mbi-mti-realtime.service",)
    assert plan.start == ("mbi-mti-realtime.service",)
    assert "WantedBy=multi-user.target" in plan.units[0].content


def test_compile_platform_aggregates_all_profile_units() -> None:
    compiler = SystemdCompiler()
    mti_meta, mti_config = _mti_bundle()
    sni_meta, sni_config = _sni_bundle()
    mti_config = _triggered(mti_config)
    sni_config = _triggered(sni_config)

    platform_plan = compiler.compile_platform([(mti_meta, mti_config), (sni_meta, sni_config)])

    names = {unit.name for unit in platform_plan.units}
    assert "mbi-mti.service" in names
    assert "mbi-mti.timer" in names
    assert "mbi-sni.service" in names
    assert "mbi-sni.timer" in names
    assert platform_plan.enable == ("mbi-mti.timer", "mbi-sni.timer")
    assert platform_plan.start == ("mbi-mti.timer", "mbi-sni.timer")


def test_timer_includes_randomized_delay_jitter() -> None:
    compiler = SystemdCompiler()
    metadata = ProfileMetadata(
        id="alpha",
        name="Alpha",
        domain="Intelligence",
        description="Alpha profile",
        enabled=True,
        config_version=1,
    )
    unit = compiler._timer(
        "mbi-alpha.timer",
        "mbi-alpha.service",
        ("Mon..Fri *-*-* 08:00:00 Asia/Ho_Chi_Minh",),
        metadata,
    )

    assert "RandomizedDelaySec=30" in unit.content
