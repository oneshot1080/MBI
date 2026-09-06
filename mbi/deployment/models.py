"""Immutable deployment artifacts and the sole owner of host runtime paths."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True, slots=True)
class DeploymentPaths:
    """Host locations shared by the compiler, installer and operator runbook."""

    service_user: str = "mti-digest"
    service_group: str = "mti-digest"
    state_root: PurePosixPath = PurePosixPath("/var/lib/mti-digest")
    environment_file: PurePosixPath = PurePosixPath("/etc/mti-digest/mti-digest.env")
    runtime_directory: PurePosixPath = PurePosixPath("/var/lib/mti-digest/runtime")
    work_directory: PurePosixPath = PurePosixPath("/var/lib/mti-digest/work")
    codex_home: PurePosixPath = PurePosixPath("/var/lib/mti-digest/codex-runtime")
    python: PurePosixPath = PurePosixPath("/var/lib/mti-digest/runtime/.venv/bin/python")
    config: PurePosixPath = PurePosixPath("/var/lib/mti-digest/runtime/config/production.toml")
    timeout_start_seconds: int = 3300
    unit_prefix: str = "mti-digest"
    profile_id: str | None = None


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
