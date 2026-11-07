"""Tests for sanitized configuration audit records."""

from __future__ import annotations

import json
from pathlib import Path

from ui._lib.audit import AuditEvent, append_audit_event


def test_append_audit_event_records_only_sanitized_fields(tmp_path: Path) -> None:
    append_audit_event(
        tmp_path,
        AuditEvent.config_saved("service.toml", "a" * 40, "b" * 64),
    )

    record = json.loads((tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8"))
    assert record["action"] == "config-save"
    assert record["member"] == "service.toml"
    assert record["commit"] == "a" * 40
    assert record["bundle_hash"] == "b" * 64
    assert set(record) == {"action", "timestamp", "member", "commit", "bundle_hash"}


def test_reverted_audit_event_has_the_same_sanitized_shape(tmp_path: Path) -> None:
    append_audit_event(
        tmp_path,
        AuditEvent.config_reverted("service.toml", "c" * 40, "d" * 64),
    )

    record = json.loads((tmp_path / "admin-audit.jsonl").read_text(encoding="utf-8"))
    assert record["action"] == "config-revert"
    assert set(record) == {"action", "timestamp", "member", "commit", "bundle_hash"}
