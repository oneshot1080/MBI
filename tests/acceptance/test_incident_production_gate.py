from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_runbook_defines_shadow_evidence_and_enforce_rollback_gates() -> None:
    runbook = (ROOT / "docs" / "operations-runbook.md").read_text(encoding="utf-8")
    for phrase in (
        "incident-status",
        "incident-explain",
        "zero known false suppression decisions",
        'incidents.mode = "enforce"',
        'incidents.mode = "shadow"',
        "do not roll operational state back to JSON",
    ):
        assert phrase in runbook
