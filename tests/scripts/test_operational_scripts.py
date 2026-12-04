from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.data import analyze_recent
from scripts.ops import rebase_recent

OPERATIONAL_SCRIPTS = (
    "agent_ops.py",
    "data/analyze_recent.py",
    "data/export_unread.py",
    "ops/apply_deployment.py",
    "ops/audit_local_incidents.py",
    "ops/check_job_progress.py",
    "ops/check_production_readiness.py",
    "ops/rebase_recent.py",
    "ops/reset_checkpoint_to_latest.py",
    "ops/restore_local_state.py",
    "ops/sync_dynamic_models.py",
    "setup/migrate_mbi_layout.py",
    "setup/setup_local_snapshot.py",
    "setup/setup_telegram_session.py",
)


@pytest.mark.parametrize("script", OPERATIONAL_SCRIPTS)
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
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rebased: list[int] = []

    async def rebase_recent_fn(limit: int) -> tuple[int, int, int]:
        rebased.append(limit)
        return 20, 6, 2

    application = SimpleNamespace(
        rebase_recent=rebase_recent_fn,
    )
    monkeypatch.setattr(rebase_recent, "load_profile_application", lambda *_: application)

    checkpoint = await rebase_recent.rebase("mti", 3, tmp_path / ".env")

    assert checkpoint == 6
    assert rebased == [3]


@pytest.mark.asyncio
async def test_reset_checkpoint_delegates_to_the_composed_application(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    called = False

    async def reset_checkpoint_to_latest() -> tuple[int, int]:
        nonlocal called
        called = True
        return 65000, 65620

    application = SimpleNamespace(
        reset_checkpoint_to_latest=reset_checkpoint_to_latest,
    )
    from scripts.ops import reset_checkpoint_to_latest as reset_script

    monkeypatch.setattr(reset_script, "load_profile_application", lambda *_: application)

    checkpoint = await reset_script.reset_to_latest("mti", tmp_path / ".env")

    assert checkpoint == 65620
    assert called is True


@pytest.mark.asyncio
async def test_recent_sample_delegates_analysis_to_the_composed_application(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[int, Path]] = []

    async def analyze_recent_fn(limit: int, output: Path) -> int:
        seen.append((limit, output))
        return 2

    monkeypatch.setattr(
        analyze_recent,
        "load_profile_application",
        lambda *_: SimpleNamespace(analyze_recent=analyze_recent_fn),
    )

    count = await analyze_recent.analyze("mti", tmp_path / "sample.md", 2, {}, tmp_path / ".env")

    assert count == 2
    assert seen == [(2, tmp_path / "sample.md")]


def test_scripts_do_not_import_removed_legacy_modules() -> None:
    forbidden = (
        "mbi.config",
        "mbi.source",
        "mbi.codex",
        "mbi.publisher",
        "mbi.report",
        "mbi.state",
        "mbi.pipeline",
        "mbi.models",
    )
    for path in Path("scripts").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not any(
            f"from {name} import" in text or f"import {name}" in text for name in forbidden
        ), path
