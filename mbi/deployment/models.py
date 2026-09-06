"""Immutable deployment artifacts and the sole owner of host runtime paths."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True, slots=True)
class PlatformPaths:
    """Host locations shared across profiles, control plane, and systemd units."""

    service_user: str = "mbi"
    service_group: str = "mbi"
    runtime_directory: PurePosixPath = PurePosixPath("/var/lib/mbi/runtime")
    environment_file: PurePosixPath = PurePosixPath("/etc/mbi/mbi.env")
    python: PurePosixPath = PurePosixPath("/var/lib/mbi/runtime/.venv/bin/python")
    timeout_start_seconds: int = 3300


@dataclass(frozen=True, slots=True)
class ProfileDeploymentSpec:
    profile_id: str
    work_directory: PurePosixPath
    writable_paths: tuple[PurePosixPath, ...]


@dataclass(frozen=True, slots=True)
class SystemdUnit:
    name: str
    content: str


@dataclass(frozen=True, slots=True)
class DeploymentPlan:
    units: tuple[SystemdUnit, ...]
    managed: tuple[str, ...]
    enable: tuple[str, ...]
    start: tuple[str, ...]

    def unit(self, name: str) -> SystemdUnit:
        for u in self.units:
            if u.name == name:
                return u
        raise KeyError(f"unit {name!r} not found in plan")


@dataclass(frozen=True, slots=True)
class PlatformDeploymentPlan:
    plans: tuple[DeploymentPlan, ...]
    units: tuple[SystemdUnit, ...]
    managed: tuple[str, ...]
    enable: tuple[str, ...]
    start: tuple[str, ...]

    def unit(self, name: str) -> SystemdUnit:
        for u in self.units:
            if u.name == name:
                return u
        raise KeyError(f"unit {name!r} not found in plan")
