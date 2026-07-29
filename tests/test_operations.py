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


def test_active_runbook_paths_are_generated_artifact_paths() -> None:
    runbook = (ROOT / "docs" / "operations" / "runbook.md").read_text(encoding="utf-8")
    for path in (
        "/var/lib/mti-digest/codex-runtime",
        "/var/lib/mti-digest/runtime/config/production.toml",
        "/etc/mti-digest/mti-digest.env",
    ):
        assert path in runbook
    assert "Không sửa systemd unit trực tiếp" in runbook


def test_deploy_sync_backs_up_state_before_stopping_or_activating() -> None:
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    sync_body = deploy.split("sync() {", 1)[1].split("\n}", 1)[0]

    assert "backup_state" in deploy
    assert "/var/backups/mti-digest" in deploy
    assert "state-before-deploy-" in deploy
    assert 'if [ -f "$STATE_DIR/state.json" ]' in deploy
    assert "set -- state.json" in deploy
    assert 'set -- "$@" manifests' in deploy
    assert sync_body.index("backup_state") < sync_body.index("systemctl stop mti-digest.timer")
    assert sync_body.index("backup_state") < sync_body.index(
        'activate_staged_runtime "$STAGED_RUNTIME_DIR"'
    )


def test_deploy_check_uses_configured_status_contract() -> None:
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    check_body = deploy.split("check() {", 1)[1].split("\n}", 1)[0]
    status_line = next(line for line in check_body.splitlines() if "-m mti_digest status" in line)

    assert '--config "$RUNTIME_DIR/config/production.toml"' in status_line


def test_production_config_preserves_existing_state_root() -> None:
    runtime_config = (ROOT / "config" / "runtime.toml").read_text(encoding="utf-8")

    assert 'state_directory = "/var/lib/mti-digest"' in runtime_config
    assert 'state_directory = "/var/lib/mti-digest/state"' not in runtime_config
