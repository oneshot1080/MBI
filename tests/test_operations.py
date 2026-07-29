"""Drift gates for checked-in production operations material."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_checked_in_units_use_clean_codex_home_and_hardening() -> None:
    service = (ROOT / "systemd" / "mti-digest.service").read_text(encoding="utf-8")
    for directive in (
        "User=mti-digest",
        "Group=mti-digest",
        "CODEX_HOME=/var/lib/mti-digest/codex-runtime",
        "NoNewPrivileges=true",
        "ProtectSystem=strict",
        "ProtectHome=tmpfs",
        "TimeoutStartSec=3300s",
    ):
        assert directive in service


def test_runbook_paths_are_generated_artifact_paths() -> None:
    runbook = (ROOT / "docs" / "RUNBOOK.md").read_text(encoding="utf-8")
    for path in (
        "/var/lib/mti-digest/codex-runtime",
        "/var/lib/mti-digest/runtime/config/production.toml",
        "/etc/mti-digest/mti-digest.env",
    ):
        assert path in runbook
    assert "Never edit\n`/etc/systemd/system/mti-digest*.{service,timer}`" in runbook
