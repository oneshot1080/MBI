"""Immutable identity and administrative metadata for one MBI profile."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProfileMetadata:
    """Metadata discovered from a profile-owned manifest."""

    id: str
    name: str
    domain: str
    description: str
    enabled: bool
    config_version: int
