from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_domain_and_application_do_not_import_adapters_or_deployment() -> None:
    forbidden = ("mti_digest.adapters", "mti_digest.deployment")
    for package in ("domain", "application"):
        for path in (ROOT / "mti_digest" / package).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert not any(name in text for name in forbidden), path


def test_cli_delegates_provider_construction_to_the_composition_root() -> None:
    text = (ROOT / "mti_digest" / "cli.py").read_text(encoding="utf-8")

    assert "from mti_digest.composition.application import build_application" in text
    assert "TelegramPublisher" not in text
    assert "TelegramSource" not in text
    assert "CodexRunner" not in text
