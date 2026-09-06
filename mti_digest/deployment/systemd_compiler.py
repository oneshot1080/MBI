"""Pure, deterministic compilation from ProductionConfig to systemd units."""

from __future__ import annotations

from datetime import time, timedelta

from mti_digest.configuration.models import ProductionConfig
from mti_digest.deployment.models import DeploymentPaths, DeploymentPlan, SystemdUnit

MANAGED_UNITS = (
    "mti-digest.service",
    "mti-digest.timer",
    "mti-digest-realtime.service",
    "mti-digest-overnight.service",
    "mti-digest-overnight.timer",
    "mti-digest-realtime-start.timer",
    "mti-digest-realtime-stop.service",
    "mti-digest-realtime-stop.timer",
)


class SystemdCompiler:
    def __init__(self, paths: DeploymentPaths | None = None) -> None:
        self._paths = paths or DeploymentPaths()

    @property
    def unit_prefix(self) -> str:
        return self._paths.unit_prefix

    def _managed_units(self) -> tuple[str, ...]:
        p = self.unit_prefix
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

    def compile(self, config: ProductionConfig) -> DeploymentPlan:
        if config.service.mode == "triggered":
            return self._triggered(config)
        return self._realtime(config)

    def _triggered(self, config: ProductionConfig) -> DeploymentPlan:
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
        p = self.unit_prefix
        service_name = f"{p}.service"
        timer_name = f"{p}.timer"
        timer = self._timer(timer_name, service_name, calendars)
        return DeploymentPlan(
            (self._service(service_name, "run"), timer),
            self._managed_units(),
            (timer.name,),
            (timer.name,),
        )

    def _realtime(self, config: ProductionConfig) -> DeploymentPlan:
        realtime = config.service.realtime
        p = self.unit_prefix
        stop_desc = "MTI" if p == "mti-digest" else p
        units = (
            self._service(f"{p}-realtime.service", "realtime"),
            self._service(f"{p}-overnight.service", "run"),
            self._timer(
                f"{p}-overnight.timer",
                f"{p}-overnight.service",
                self._calendars(
                    config, realtime.overnight_report_at, realtime.overnight_report_at, 60
                ),
            ),
            self._timer(
                f"{p}-realtime-start.timer",
                f"{p}-realtime.service",
                self._calendars(config, realtime.morning_report_at, realtime.morning_report_at, 60),
            ),
            SystemdUnit(
                f"{p}-realtime-stop.service",
                f"[Unit]\nDescription=Stop {stop_desc} realtime monitoring\n\n[Service]\nType=oneshot\nExecStart=/bin/systemctl stop {p}-realtime.service\n",
            ),
            self._timer(
                f"{p}-realtime-stop.timer",
                f"{p}-realtime-stop.service",
                self._calendars(config, realtime.active_end, realtime.active_end, 60),
            ),
        )
        timers = tuple(unit.name for unit in units if unit.name.endswith(".timer"))
        return DeploymentPlan(units, self._managed_units(), timers, timers)

    def _service(self, name: str, command: str) -> SystemdUnit:
        realtime = command == "realtime"
        restart = "Restart=on-failure\nRestartSec=30s\n" if realtime else ""
        paths = self._paths
        desc = "MTI digest" if paths.unit_prefix == "mti-digest" else f"{paths.unit_prefix} digest"
        cmd_arg = (
            f"--profile {paths.profile_id}" if paths.profile_id else f"--config {paths.config}"
        )
        content = (
            f"[Unit]\nDescription={desc}\nWants=network-online.target\nAfter=network-online.target\n\n[Service]\n"
            f"Type={'simple' if realtime else 'oneshot'}\nUser={paths.service_user}\nGroup={paths.service_group}\n"
            f"WorkingDirectory={paths.work_directory}\nEnvironmentFile={paths.environment_file}\n"
            f"Environment=HOME={paths.state_root}\nEnvironment=CODEX_HOME={paths.codex_home}\n"
            f"Environment=PYTHONPATH={paths.runtime_directory}\nStateDirectory={paths.service_user}\n"
            "UMask=0077\nNoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=strict\nProtectHome=tmpfs\n"
            "ProtectKernelTunables=true\nProtectKernelModules=true\nProtectControlGroups=true\nRestrictSUIDSGID=true\nLockPersonality=true\n"
            f"ReadWritePaths={paths.state_root}\nTimeoutStartSec={paths.timeout_start_seconds}s\n{restart}"
            f"ExecStart={paths.python} -m mti_digest {command} {cmd_arg}\n"
        )
        return SystemdUnit(name, content)

    def _timer(self, name: str, service: str, calendars: tuple[str, ...]) -> SystemdUnit:
        on_calendar = "".join(f"OnCalendar={calendar}\n" for calendar in calendars)
        desc = (
            "MTI digest trigger"
            if self.unit_prefix == "mti-digest"
            else f"{self.unit_prefix} trigger"
        )
        return SystemdUnit(
            name,
            f"[Unit]\nDescription={desc}\n\n[Timer]\n{on_calendar}Persistent=true\nAccuracySec=1s\nRandomizedDelaySec=0\nUnit={service}\n\n[Install]\nWantedBy=timers.target\n",
        )

    @staticmethod
    def _calendars(
        config: ProductionConfig, start: time, end: time, every_minutes: int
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
        values: list[str] = []
        while current <= final:
            total_minutes = int(current.total_seconds() // 60)
            values.append(
                f"{days} *-*-* {total_minutes // 60:02d}:{total_minutes % 60:02d}:00 {config.service.timezone.key}"
            )
            current += interval
        return tuple(values)
