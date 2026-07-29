"""Pure deterministic compilation from validated config to systemd units."""

from __future__ import annotations

from datetime import time

from mti_digest.configuration.models import ProductionConfig
from mti_digest.deployment.models import DeploymentPlan, SystemdUnit


class SystemdCompiler:
    def compile(self, settings: ProductionConfig) -> DeploymentPlan:
        if settings.service.mode == "triggered":
            return self._triggered(settings)
        return self._realtime(settings)

    def _triggered(self, settings: ProductionConfig) -> DeploymentPlan:
        trigger = settings.service.trigger
        if trigger.active_start is None:
            raise ValueError("validated triggered settings must provide an active start")
        calendar = (
            trigger.raw_calendar
            if trigger.schedule_type == "raw_calendar"
            else self._calendar(settings, trigger.active_start, trigger.active_end)
        )
        if calendar is None:
            raise ValueError("validated triggered settings must provide a calendar")
        service = SystemdUnit("mti-digest.service", self._service("run"))
        timer = SystemdUnit(
            "mti-digest.timer",
            "[Unit]\nDescription=MTI digest trigger\n\n[Timer]\n"
            f"OnCalendar={calendar}\nPersistent=true\nUnit=mti-digest.service\n\n[Install]\nWantedBy=timers.target\n",
        )
        return DeploymentPlan((service, timer), (timer.name,), (timer.name,))

    def _realtime(self, settings: ProductionConfig) -> DeploymentPlan:
        service = SystemdUnit("mti-digest-realtime.service", self._service("realtime"))
        overnight = SystemdUnit("mti-digest-overnight.service", self._service("run"))
        return DeploymentPlan(
            (
                service,
                overnight,
                self._timer(
                    "mti-digest-overnight.timer",
                    "mti-digest-overnight.service",
                    self._calendar(settings, settings.service.realtime.overnight_report_at),
                ),
                self._timer(
                    "mti-digest-realtime-start.timer",
                    "mti-digest-realtime.service",
                    self._calendar(settings, settings.service.realtime.morning_report_at),
                ),
                SystemdUnit(
                    "mti-digest-realtime-stop.service",
                    "[Service]\nType=oneshot\nExecStart=/bin/systemctl stop mti-digest-realtime.service\n",
                ),
                self._timer(
                    "mti-digest-realtime-stop.timer",
                    "mti-digest-realtime-stop.service",
                    self._calendar(settings, settings.service.realtime.active_end),
                ),
            ),
            (
                "mti-digest-overnight.timer",
                "mti-digest-realtime-start.timer",
                "mti-digest-realtime-stop.timer",
            ),
            (
                "mti-digest-overnight.timer",
                "mti-digest-realtime-start.timer",
                "mti-digest-realtime-stop.timer",
            ),
        )

    @staticmethod
    def _service(command: str) -> str:
        realtime = command == "realtime"
        service_type = "simple" if realtime else "oneshot"
        restart = "Restart=on-failure\nRestartSec=30s\n" if realtime else ""
        return (
            "[Unit]\nDescription=MTI digest\n\n[Service]\n"
            f"Type={service_type}\nUser=mti-digest\nGroup=mti-digest\n"
            "EnvironmentFile=/etc/mti-digest/mti-digest.env\n"
            "Environment=HOME=/var/lib/mti-digest\nEnvironment=CODEX_HOME=/var/lib/mti-digest/codex\n"
            "Environment=PYTHONPATH=/var/lib/mti-digest/runtime\nStateDirectory=mti-digest\n"
            "WorkingDirectory=/var/lib/mti-digest/work\nUMask=0077\nNoNewPrivileges=true\n"
            "ProtectSystem=strict\nProtectHome=tmpfs\nTimeoutStartSec=55min\n"
            f"{restart}ExecStart=/var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest {command} "
            "--config /var/lib/mti-digest/runtime/config/production.toml\n"
        )

    @staticmethod
    def _timer(name: str, service: str, calendar: str) -> SystemdUnit:
        return SystemdUnit(
            name,
            f"[Timer]\nOnCalendar={calendar}\nPersistent=true\nUnit={service}\n\n[Install]\nWantedBy=timers.target\n",
        )

    @staticmethod
    def _calendar(settings: ProductionConfig, start: time, end: time | None = None) -> str:
        days = (
            "Mon..Fri"
            if settings.service.active_days == (0, 1, 2, 3, 4)
            else ",".join(
                ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[day]
                for day in settings.service.active_days
            )
        )
        hour = f"{start.hour:02d}"
        if end is not None:
            return f"{days} *-*-* {hour}..{end.hour:02d}:00:00 {settings.service.timezone.key}"
        return f"{days} *-*-* {hour}:{start.minute:02d}:00 {settings.service.timezone.key}"
