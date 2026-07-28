"""Immutable, inspectable deployment artifacts."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SystemdUnit:
    name: str
    content: str


@dataclass(frozen=True, slots=True)
class DeploymentPlan:
    units: tuple[SystemdUnit, ...]
    enable: tuple[str, ...]
    start: tuple[str, ...]
