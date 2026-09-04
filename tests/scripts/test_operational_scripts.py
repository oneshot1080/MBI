from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import analyze_recent_mti, rebase_recent_mti


@pytest.mark.parametrize(
    "script",
    (
        "analyze_recent_mti.py",
        "export_unread_mti.py",
        "rebase_recent_mti.py",
        "reset_checkpoint_to_latest.py",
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


@pytest.mark.asyncio
async def test_rebase_delegates_the_atomic_operation_to_the_composed_application(
    monkeypatch, tmp_path: Path
) -> None:
    rebased: list[int] = []

    async def rebase_recent(limit: int) -> tuple[int, int, int]:
        rebased.append(limit)
        return 20, 6, 2

    application = SimpleNamespace(
        rebase_recent=rebase_recent,
    )
    monkeypatch.setattr(rebase_recent_mti, "load_application", lambda *_: application)

    checkpoint = await rebase_recent_mti.rebase(Path("production.toml"), 3, tmp_path / ".env")

    assert checkpoint == 6
    assert rebased == [3]


@pytest.mark.asyncio
async def test_reset_checkpoint_delegates_to_the_composed_application(
    monkeypatch, tmp_path: Path
) -> None:
    called = False

    async def reset_checkpoint_to_latest() -> tuple[int, int]:
        nonlocal called
        called = True
        return 65000, 65620

    application = SimpleNamespace(
        reset_checkpoint_to_latest=reset_checkpoint_to_latest,
    )
    from scripts import reset_checkpoint_to_latest as reset_script

    monkeypatch.setattr(reset_script, "load_application", lambda *_: application)

    checkpoint = await reset_script.reset_to_latest(Path("production.toml"), tmp_path / ".env")

    assert checkpoint == 65620
    assert called is True


@pytest.mark.asyncio
async def test_recent_sample_delegates_analysis_to_the_composed_application(
    monkeypatch, tmp_path: Path
) -> None:
    seen: list[tuple[int, Path]] = []

    async def analyze_recent(limit: int, output: Path) -> int:
        seen.append((limit, output))
        return 2

    monkeypatch.setattr(
        analyze_recent_mti,
        "load_application",
        lambda *_: SimpleNamespace(analyze_recent=analyze_recent),
    )

    count = await analyze_recent_mti.analyze(
        Path("production.toml"), tmp_path / "sample.md", 2, {}, tmp_path / ".env"
    )

    assert count == 2
    assert seen == [(2, tmp_path / "sample.md")]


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
