from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).parents[1]


def test_domain_and_application_do_not_import_adapters_or_deployment() -> None:
    forbidden = ("mti_digest.adapters", "mti_digest.deployment")
    for package in ("domain", "application"):
        for path in (ROOT / "mti_digest" / package).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert not any(name in text for name in forbidden), path
