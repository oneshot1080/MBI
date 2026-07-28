from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

import scripts.check_production_readiness as readiness
from scripts.check_production_readiness import Dependencies, main, run


def _write_layout(root: Path) -> Path:
    (root / "config").mkdir()
    (root / "systemd").mkdir()
    (root / "docs").mkdir()
    config = root / "config" / "rules.toml"
    config.write_text(
        """
[profile]
id = "mti"
timezone = "Asia/Ho_Chi_Minh"
[telegram]
api_id = "${MTI_API_ID}"
api_hash = "${MTI_API_HASH}"
session = "${MTI_SOURCE_SESSION}"
source_channel = "${MTI_SOURCE_CHANNEL}"
bot_token = "${MTI_BOT_TOKEN}"
destination_chat = "${MTI_DESTINATION_CHAT}"
[batch]
messages_per_batch = 1
max_characters = 1
[codex]
binary = "${MTI_CODEX_BIN}"
model = "gpt-5.6-luna"
timeout_seconds = 1
max_attempts = 1
[report]
retention_days = 1
[delivery]
max_attempts = 1
retry_delay_seconds = 1.0
[priorities]
high = 1
[evidence_policy]
mode = "test"
[validation]
criteria_numeric_ranges = {}
[catalogs]
products = []
[[rules]]
id = "rule"
enabled = true
priority = "high"
description = "test"
[rules.criteria]
product_catalog = "products"
""".strip(),
        encoding="utf-8",
    )
    (root / "systemd" / "mti-digest.service").write_text(
        "EnvironmentFile=/etc/mti-digest/mti-digest.env\n"
        "User=mti-digest\n"
        "ExecStart=/var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest run\n",
        encoding="utf-8",
    )
    (root / "systemd" / "mti-digest.timer").write_text(
        "OnCalendar=Mon..Fri *-*-* 07..18:00:00 Asia/Ho_Chi_Minh\n"
        "Unit=mti-digest.service\n",
        encoding="utf-8",
    )
    (root / "deploy.sh").write_text("#!/bin/sh\nsync) sync ;;\ncheck) check ;;", encoding="utf-8")
    (root / "docs" / "RUNBOOK.md").write_text("runbook", encoding="utf-8")
    return config


def _deps(root: Path, git_status: str = "") -> Dependencies:
    return Dependencies(
        root=root,
        environ={},
        git_status=lambda: git_status,
        run_command=lambda _args: CompletedProcess([], 0, "", ""),
    )


def test_local_mode_passes_for_clean_repository(tmp_path: Path) -> None:
    config = _write_layout(tmp_path)

    results = run("local", config, _deps(tmp_path))

    assert {result.status for result in results} == {"PASS"}


def test_local_mode_reports_dirty_worktree(tmp_path: Path) -> None:
    config = _write_layout(tmp_path)

    results = run("local", config, _deps(tmp_path, " M README.md"))

    dirty = next(result for result in results if result.name == "git worktree")
    assert dirty.status == "FAIL"


def test_runtime_reports_session_and_codex_checks_separately(tmp_path: Path, monkeypatch) -> None:
    config = _write_layout(tmp_path)
    session = tmp_path / "telegram.session"
    binary = tmp_path / "codex"
    session.write_text("session", encoding="utf-8")
    binary.write_text("binary", encoding="utf-8")
    binary.chmod(0o700)
    app_config = SimpleNamespace(
        telegram=SimpleNamespace(session=session),
        codex=SimpleNamespace(binary=binary),
    )
    commands: list[tuple[str, ...]] = []
    monkeypatch.setattr(readiness, "load_config", lambda _path, _environ: app_config)
    monkeypatch.setattr(readiness, "_SERVICE_STATE_ROOT", tmp_path)
    deps = Dependencies(
        root=tmp_path,
        environ={},
        git_status=lambda: "",
        run_command=lambda args: commands.append(tuple(args)) or CompletedProcess(args, 0, "", ""),
    )

    results = run("runtime", config, deps)

    assert {result.name for result in results} >= {"Telegram session", "Codex executable", "Codex validation"}
    assert any("validate" in command for command in commands)


def test_full_mode_reports_dry_run_failure(tmp_path: Path, monkeypatch) -> None:
    config = _write_layout(tmp_path)
    session = tmp_path / "telegram.session"
    binary = tmp_path / "codex"
    session.write_text("session", encoding="utf-8")
    binary.write_text("binary", encoding="utf-8")
    binary.chmod(0o700)
    app_config = SimpleNamespace(
        telegram=SimpleNamespace(session=session),
        codex=SimpleNamespace(binary=binary),
    )
    monkeypatch.setattr(readiness, "load_config", lambda _path, _environ: app_config)
    monkeypatch.setattr(readiness, "_SERVICE_STATE_ROOT", tmp_path)
    deps = Dependencies(
        root=tmp_path,
        environ={},
        git_status=lambda: "",
        run_command=lambda args: CompletedProcess(args, 40 if "run" in args else 0, "", ""),
    )

    results = run("full", config, deps)

    dry_run = next(result for result in results if result.name == "dry-run")
    assert dry_run.status == "FAIL"
    assert dry_run.detail == "command exited with status 40"


def test_main_does_not_print_environment_values(tmp_path: Path, capsys) -> None:
    config = _write_layout(tmp_path)
    deps = Dependencies(
        root=tmp_path,
        environ={"MTI_API_ID": "secret-value"},
        git_status=lambda: "",
        run_command=lambda args: CompletedProcess(args, 0, "", ""),
    )

    assert main(["runtime", "--config", str(config)], deps=deps) == 1

    assert "secret-value" not in capsys.readouterr().out
