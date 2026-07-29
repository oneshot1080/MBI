from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from mti_digest.domain.models import Checkpoint, Message
from scripts import rebase_recent_mti


@pytest.mark.parametrize(
    "script",
    (
        "analyze_recent_mti.py",
        "export_unread_mti.py",
        "rebase_recent_mti.py",
        "check_production_readiness.py",
        "setup_telegram_session.py",
    ),
)
def test_operational_scripts_expose_network_free_help(script: str) -> None:
    completed = subprocess.run(
        [sys.executable, str(Path("scripts") / script), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0
    assert "usage:" in completed.stdout.lower()


class _Source:
    async def fetch_recent(self, limit: int) -> tuple[Message, ...]:
        assert limit == 3
        return (
            Message(7, datetime(2026, 7, 29, tzinfo=UTC), "one", None, None, None, None),
            Message(8, datetime(2026, 7, 29, tzinfo=UTC), "two", None, None, None, None),
        )


@pytest.mark.asyncio
async def test_rebase_uses_the_composed_application_with_a_fake_source(
    monkeypatch, tmp_path: Path
) -> None:
    rebased: list[int] = []
    application = SimpleNamespace(
        state_dir=tmp_path,
        source=_Source(),
        checkpoints=SimpleNamespace(load_required=lambda: Checkpoint(20)),
        rebase=lambda message_id: rebased.append(message_id),
    )
    monkeypatch.setattr(rebase_recent_mti, "load_application", lambda *_: application)

    checkpoint = await rebase_recent_mti.rebase(Path("production.toml"), 3, tmp_path / ".env")

    assert checkpoint == 6
    assert rebased == [6]


def test_scripts_do_not_import_removed_legacy_modules() -> None:
    forbidden = (
        "mti_digest.config",
        "mti_digest.source",
        "mti_digest.codex",
        "mti_digest.publisher",
        "mti_digest.report",
        "mti_digest.state",
        "mti_digest.pipeline",
        "mti_digest.models",
    )
    for path in Path("scripts").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not any(
            f"from {name} import" in text or f"import {name}" in text for name in forbidden
        ), path
