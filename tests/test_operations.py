"""Static gates for installed production operation files."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_installed_systemd_entrypoint_matches_the_compiled_production_config_contract() -> None:
    service = (ROOT / "systemd" / "mti-digest.service").read_text(encoding="utf-8")
    assert "User=mti-digest" in service
    assert "EnvironmentFile=/etc/mti-digest/mti-digest.env" in service
    assert "ProtectHome=tmpfs" in service
    assert (
        "-m mti_digest run --config /var/lib/mti-digest/runtime/config/production.toml" in service
    )


def test_deployer_stages_and_validates_runtime_before_replacing_the_live_service() -> None:
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    assert 'validate_application "$STAGED_RUNTIME_DIR"' in deploy
    assert 'compile_and_verify_units "$STAGED_RUNTIME_DIR"' in deploy
    assert deploy.index('compile_and_verify_units "$STAGED_RUNTIME_DIR"') < deploy.index(
        "systemctl stop mti-digest.service"
    )
