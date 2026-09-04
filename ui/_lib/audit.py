"""Sanitized audit records for administrative configuration changes."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """A configuration audit record with no source or secret content."""

    action: str
    timestamp: str
    member: str
    commit: str
    bundle_hash: str

    @classmethod
    def config_saved(cls, member: str, commit: str, bundle_hash: str) -> AuditEvent:
        """Create the audit record for one activated configuration change."""
        return cls("config-save", _timestamp(), member, commit, bundle_hash)

    @classmethod
    def config_reverted(cls, member: str, commit: str, bundle_hash: str) -> AuditEvent:
        """Create the audit record for one Git revert."""
        return cls("config-revert", _timestamp(), member, commit, bundle_hash)


def append_audit_event(checkout: Path, event: AuditEvent) -> None:
    """Append a single sanitized audit record without exposing configuration text."""
    with (checkout / "admin-audit.jsonl").open("a", encoding="utf-8") as audit_file:
        audit_file.write(json.dumps(asdict(event), sort_keys=True) + "\n")


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
