"""Readiness checks must validate typed config without leaking secrets."""

from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

import scripts.check_production_readiness as readiness
from scripts.check_production_readiness import Dependencies, run

ROOT = Path(__file__).parents[1]


def test_runtime_readiness_uses_provider_settings_and_redacts_environment(
    monkeypatch, tmp_path: Path
) -> None:
    session, binary = tmp_path / "session", tmp_path / "codex"
    session.write_text("state", encoding="utf-8")
    binary.write_text("bin", encoding="utf-8")
    binary.chmod(0o700)
    config = SimpleNamespace(
        providers=SimpleNamespace(
            telegram=SimpleNamespace(session=session), codex=SimpleNamespace(binary=binary)
        )
    )
    monkeypatch.setattr(readiness, "load_production_config", lambda _path, _env: config)
    monkeypatch.setattr(readiness, "_SERVICE_STATE_ROOT", tmp_path)
    deps = Dependencies(
        tmp_path,
        {"MTI_API_HASH": "must-not-leak"},
        lambda: "",
        lambda args: CompletedProcess(args, 0, "", ""),
    )
    result = run("runtime", tmp_path / "production.toml", deps)
    assert {item.name for item in result} >= {
        "Telegram session",
        "Codex executable",
        "Codex validation",
    }
    assert all("must-not-leak" not in item.detail for item in result)


def test_local_readiness_compiles_the_real_production_plan() -> None:
    result = readiness._check_deployment_plan(
        Path("config/production.toml"),
        {},
    )

    assert result.status == "PASS"
    assert result.detail == "2 units; 1 timers"


def test_local_readiness_uses_the_active_runbook_path() -> None:
    deps = Dependencies(ROOT, {}, lambda: "", lambda args: CompletedProcess(args, 0, "", ""))

    results = readiness._local_checks(Path("config/production.toml"), deps)

    runbook = next(item for item in results if item.name == "runbook")
    assert runbook.status == "PASS"
