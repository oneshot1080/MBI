"""Pure, deterministic compilation from ProfileConfig to systemd units."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import time, timedelta
from pathlib import PurePosixPath

from mbi.configuration.models import ProductionConfig, ProfileConfig
from mbi.deployment.models import (
    DeploymentPlan,
    PlatformDeploymentPlan,
    PlatformPaths,
    ProfileDeploymentSpec,
    SystemdUnit,
)
from mbi.domain.profile import ProfileMetadata


def spec_for_profile(
    profile: ProfileMetadata, config: ProfileConfig | ProductionConfig
) -> ProfileDeploymentSpec:
    """Derive standard runtime directories that require write access for a profile."""
    if hasattr(config.runtime, "database"):
        work = PurePosixPath(str(config.runtime.work_directory))
        db = PurePosixPath(str(config.runtime.database))
        reports = PurePosixPath(str(config.runtime.report_directory))
        locks = PurePosixPath(str(getattr(config.runtime, "lock_directory", work / "locks")))
        paths = {work, db, reports, locks}
        telegram = (
            config.providers.telegram
            if hasattr(config.providers, "telegram")
            else config.providers.get("telegram", {})
        )
        session = telegram.session if hasattr(telegram, "session") else telegram.get("session")
        if session:
            paths.add(PurePosixPath(str(session)).parent)
        if db.parent not in (PurePosixPath("/"), PurePosixPath("/var")):
            paths.add(db.parent)
    else:
        state_dir = PurePosixPath(
            str(getattr(config.runtime, "state_directory", f"/var/lib/{profile.id}"))
        )
        work = PurePosixPath(str(getattr(config.runtime, "work_directory", state_dir / "work")))
        reports = PurePosixPath(
            str(getattr(config.runtime, "report_directory", state_dir / "reports"))
        )
        paths = {state_dir, work, reports}
    return ProfileDeploymentSpec(
        profile_id=profile.id,
        work_directory=work,
        writable_paths=tuple(sorted(paths, key=lambda p: str(p))),
    )


class SystemdCompiler:
    def __init__(self, paths: PlatformPaths | None = None) -> None:
        self._paths = paths or PlatformPaths()

    @property
    def paths(self) -> PlatformPaths:
        return self._paths

    def _managed_units_for_profile(self, profile_id: str) -> tuple[str, ...]:
        p = f"mbi-{profile_id}"
        return (
            f"{p}.service",
            f"{p}.timer",
            f"{p}-realtime.service",
            f"{p}-overnight.service",
            f"{p}-overnight.timer",
            f"{p}-realtime-start.timer",
            f"{p}-realtime-stop.service",
            f"{p}-realtime-stop.timer",
        )

    def compile_profile(
        self,
        profile: ProfileMetadata,
        config: ProfileConfig | ProductionConfig,
        spec: ProfileDeploymentSpec | None = None,
    ) -> DeploymentPlan:
        deployment_spec = spec or spec_for_profile(profile, config)
        if config.service.mode == "triggered":
            return self._triggered(profile, config, deployment_spec)
        return self._realtime(profile, config, deployment_spec)

    def compile_platform(
        self,
        profiles: Sequence[tuple[ProfileMetadata, ProfileConfig | ProductionConfig]],
    ) -> PlatformDeploymentPlan:
        plans: list[DeploymentPlan] = []
        all_units: list[SystemdUnit] = []
        all_managed: list[str] = []
        all_enable: list[str] = []
        all_start: list[str] = []

        for profile, config in profiles:
            plan = self.compile_profile(profile, config)
            plans.append(plan)
            all_units.extend(plan.units)
            all_managed.extend(plan.managed)
            all_enable.extend(plan.enable)
            all_start.extend(plan.start)

        return PlatformDeploymentPlan(
            plans=tuple(plans),
            units=tuple(all_units),
            managed=tuple(dict.fromkeys(all_managed)),
            enable=tuple(dict.fromkeys(all_enable)),
            start=tuple(dict.fromkeys(all_start)),
        )

    def compile(self, config: ProductionConfig | ProfileConfig) -> DeploymentPlan:
        """Compatibility compile for legacy callers or single ProductionConfig."""
        if hasattr(config, "metadata"):
            profile = getattr(config, "metadata")
        else:
            profile = ProfileMetadata(
                id="mti",
                name="MTI — MB Threat Intelligence",
                domain="Threat Intelligence",
                description="Legacy compilation profile",
                enabled=True,
                config_version=getattr(config, "config_version", 1),
            )
        return self.compile_profile(profile, config)

    def _triggered(
        self,
        profile: ProfileMetadata,
        config: ProfileConfig | ProductionConfig,
        spec: ProfileDeploymentSpec,
    ) -> DeploymentPlan:
        trigger = config.service.trigger
        if trigger.schedule_type == "raw_calendar":
            if trigger.raw_calendar is None:
                raise ValueError("raw calendar is required")
            calendars: tuple[str, ...] = (trigger.raw_calendar,)
        elif trigger.active_start is not None and trigger.active_end is not None:
            calendars = self._calendars(
                config, trigger.active_start, trigger.active_end, trigger.every_minutes or 60
            )
        else:
            raise ValueError("structured trigger requires active bounds")

        p = f"mbi-{profile.id}"
        service_name = f"{p}.service"
        timer_name = f"{p}.timer"
        service = self._service(service_name, "run", profile, spec)
        timer = self._timer(timer_name, service_name, calendars, profile)
        managed = self._managed_units_for_profile(profile.id)
        return DeploymentPlan(
            units=(service, timer),
            managed=managed,
            enable=(timer.name,),
            start=(timer.name,),
        )

    def _realtime(
        self,
        profile: ProfileMetadata,
        config: ProfileConfig | ProductionConfig,
        spec: ProfileDeploymentSpec,
    ) -> DeploymentPlan:
        realtime = config.service.realtime
        p = f"mbi-{profile.id}"
        if realtime.continuous:
            service = self._service(f"{p}-realtime.service", "realtime", profile, spec)
            managed = self._managed_units_for_profile(profile.id)
            return DeploymentPlan((service,), managed, (service.name,), (service.name,))
        units = (
            self._service(f"{p}-realtime.service", "realtime", profile, spec),
            self._service(f"{p}-overnight.service", "run", profile, spec),
            self._timer(
                f"{p}-overnight.timer",
                f"{p}-overnight.service",
                self._calendars(
                    config, realtime.overnight_report_at, realtime.overnight_report_at, 60
                ),
                profile,
            ),
            self._timer(
                f"{p}-realtime-start.timer",
                f"{p}-realtime.service",
                self._calendars(config, realtime.morning_report_at, realtime.morning_report_at, 60),
                profile,
            ),
            SystemdUnit(
                f"{p}-realtime-stop.service",
                f"[Unit]\nDescription=Stop MBI {profile.name} realtime monitoring\n\n[Service]\nType=oneshot\nExecStart=/bin/systemctl stop {p}-realtime.service\n",
            ),
            self._timer(
                f"{p}-realtime-stop.timer",
                f"{p}-realtime-stop.service",
                self._calendars(config, realtime.active_end, realtime.active_end, 60),
                profile,
            ),
        )
        managed = self._managed_units_for_profile(profile.id)
        timers = tuple(unit.name for unit in units if unit.name.endswith(".timer"))
        return DeploymentPlan(units, managed, timers, timers)

    def _service(
        self,
        name: str,
        command: str,
        profile: ProfileMetadata,
        spec: ProfileDeploymentSpec,
    ) -> SystemdUnit:
        realtime = command == "realtime"
        restart = "Restart=on-failure\nRestartSec=30s\n" if realtime else ""
        install = "[Install]\nWantedBy=multi-user.target\n" if realtime else ""
        paths = self._paths
        desc = f"MBI {profile.name} service"
        writable_paths = set(spec.writable_paths)
        writable_paths.add(paths.runtime_directory.parent / "admin")
        writable_paths.add(paths.runtime_directory.parent / "codex-runtime")
        writable = " ".join(str(p) for p in sorted(writable_paths, key=str))
        job_trigger = "realtime" if realtime else "systemd"
        content = (
            f"[Unit]\nDescription={desc}\nWants=network-online.target\nAfter=network-online.target\n\n[Service]\n"
            f"Type={'simple' if realtime else 'oneshot'}\nUser={paths.service_user}\nGroup={paths.service_group}\n"
            f"WorkingDirectory={spec.work_directory}\nEnvironmentFile={paths.environment_file}\n"
            f"Environment=HOME={paths.runtime_directory.parent}\n"
            f"Environment=CODEX_HOME={paths.runtime_directory.parent / 'codex-runtime'}\n"
            f"Environment=MBI_ADMIN_STATE_DIR={paths.runtime_directory.parent / 'admin'}\n"
            f"Environment=MBI_CONFIG_ROOT={paths.runtime_directory / 'config/profiles'}\n"
            f"Environment=PYTHONPATH={paths.runtime_directory}\n"
            f"Environment=MBI_JOB_TRIGGER={job_trigger}\n"
            f"Environment=MBI_JOB_UNIT={name}\n"
            "UMask=0077\nNoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=strict\nProtectHome=tmpfs\n"
            "ProtectKernelTunables=true\nProtectKernelModules=true\nProtectControlGroups=true\nRestrictSUIDSGID=true\nLockPersonality=true\n"
            f"ReadWritePaths={writable}\nTimeoutStartSec={paths.timeout_start_seconds}s\n{restart}"
            f"ExecStart={paths.python} -m mbi {command} --profile {profile.id}\n{install}"
        )
        return SystemdUnit(name, content)

    def _timer(
        self,
        name: str,
        service: str,
        calendars: tuple[str, ...],
        profile: ProfileMetadata,
    ) -> SystemdUnit:
        on_calendar = "".join(f"OnCalendar={calendar}\n" for calendar in calendars)
        desc = f"MBI {profile.name} timer"
        return SystemdUnit(
            name,
            f"[Unit]\nDescription={desc}\n\n[Timer]\n{on_calendar}Persistent=true\nAccuracySec=1s\nRandomizedDelaySec=30\nUnit={service}\n\n[Install]\nWantedBy=timers.target\n",
        )

    @staticmethod
    def _calendars(
        config: ProfileConfig | ProductionConfig, start: time, end: time, every_minutes: int
    ) -> tuple[str, ...]:
        days = (
            "Mon..Fri"
            if config.service.active_days == (0, 1, 2, 3, 4)
            else ",".join(
                ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[day]
                for day in config.service.active_days
            )
        )
        current = timedelta(hours=start.hour, minutes=start.minute)
        final = timedelta(hours=end.hour, minutes=end.minute)
        interval = timedelta(minutes=every_minutes)
        calendars: list[str] = []
        while current <= final:
            total_seconds = int(current.total_seconds())
            hours, remainder = divmod(total_seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            formatted_time = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
            calendars.append(f"{days} *-*-* {formatted_time} {config.service.timezone}")
            current += interval
        return tuple(calendars)


def compile_profile(
    profile: ProfileMetadata,
    config: ProfileConfig | ProductionConfig,
    paths: PlatformPaths | None = None,
    spec: ProfileDeploymentSpec | None = None,
) -> DeploymentPlan:
    return SystemdCompiler(paths).compile_profile(profile, config, spec)


def compile_platform(
    profiles: Sequence[tuple[ProfileMetadata, ProfileConfig | ProductionConfig]],
    paths: PlatformPaths | None = None,
) -> PlatformDeploymentPlan:
    return SystemdCompiler(paths).compile_platform(profiles)


__all__ = [
    "SystemdCompiler",
    "compile_platform",
    "compile_profile",
    "spec_for_profile",
]
