"""Tests for mti-admin systemd service, sudoers policy, and deployment lifecycle."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


def _shell() -> Path:
    discovered = shutil.which("sh")
    if discovered:
        return Path(discovered)
    git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
    if git_bash.is_file():
        return git_bash
    pytest.skip("a POSIX shell is required for deploy lifecycle tests")


def _shell_path(path: Path) -> str:
    resolved = path.resolve()
    if os.name == "nt":
        value = resolved.as_posix()
        return f"/{value[0].lower()}{value[2:]}"
    return resolved.as_posix()


def test_admin_service_is_tailscale_bound_and_hardened() -> None:
    unit = (ROOT / "systemd/mti-admin.service").read_text(encoding="utf-8")
    assert (
        "--host ${MTI_ADMIN_TAILSCALE_IP}" in unit
        or "--server.address=${MTI_ADMIN_TAILSCALE_IP}" in unit
    )
    assert "User=mti-admin" in unit
    assert "Group=mti-admin" in unit
    assert "SupplementaryGroups=mti-digest" in unit
    assert "ProtectSystem=strict" in unit
    assert (
        "ReadWritePaths=/var/lib/mti-digest /etc/systemd/system "
        "/var/backups/mti-digest /var/log/mti-digest" in unit
    )
    assert "NoNewPrivileges=true" not in unit  # sudo needs setuid elevation
    assert "RestrictSUIDSGID=true" not in unit  # sudo needs setuid elevation
    assert "0.0.0.0" not in unit
    assert "EnvironmentFile=/etc/mti-admin/mti-admin.env" in unit
    assert "--port 8501" in unit or "--server.port=8501" in unit
    assert "WantedBy=multi-user.target" in unit


def test_admin_sudoers_policy_is_least_privilege() -> None:
    sudoers_path = ROOT / "systemd/mti-admin.sudoers"
    assert sudoers_path.is_file(), "systemd/mti-admin.sudoers must exist"
    sudoers = sudoers_path.read_text(encoding="utf-8")

    assert "mti-admin" in sudoers
    assert "/usr/local/libexec/mti-admin-privileged" in sudoers

    # Must enumerate exactly the approved actions: sync, start-triggered, start-realtime, status, reset-checkpoint
    expected_actions = {"sync", "start-triggered", "start-realtime", "status", "reset-checkpoint"}
    for action in expected_actions:
        assert f"/usr/local/libexec/mti-admin-privileged {action}" in sudoers

    # No wildcard command rules allowed
    for line in sudoers.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        assert "*" not in stripped, f"Wildcard rule forbidden in sudoers: {stripped}"

    # visudo syntax check
    if shutil.which("visudo"):
        completed = subprocess.run(
            ["visudo", "-cf", str(sudoers_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr


def test_privileged_wrapper_action_allowlist_matches_sudoers() -> None:
    from scripts.mti_admin_privileged import ALLOWED_ACTIONS

    sudoers = (ROOT / "systemd/mti-admin.sudoers").read_text(encoding="utf-8")
    matches = re.findall(r"/usr/local/libexec/mti-admin-privileged\s+([a-zA-Z0-9_-]+)", sudoers)
    assert set(matches) == set(ALLOWED_ACTIONS)


def test_deploy_sh_sync_dependencies_copies_ui_and_docs() -> None:
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    sync_body = deploy.split("sync_dependencies() {", 1)[1].split("\n}", 1)[0]
    assert '"$CHECKOUT_DIR/ui"' in sync_body
    assert '"$CHECKOUT_DIR/docs"' in sync_body


def test_deploy_sh_admin_install_validates_tailscale_ip_and_modes() -> None:
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    assert "validate_admin_tailscale_ip" in deploy or "install_admin" in deploy
    assert "0.0.0.0" in deploy
    assert "visudo" in deploy
    assert "750" in deploy
    assert "440" in deploy
    assert "/usr/local/libexec/mti-admin-privileged" in deploy
    assert "/etc/sudoers.d/mti-admin" in deploy
    assert "mti-admin.service" in deploy
    assert 'chmod 0750 "$STATE_DIR"' in deploy or 'chmod 0770 "$STATE_DIR"' in deploy
    assert 'enable --now "${ADMIN_SERVICE_DST##*/}"' in deploy


def test_deploy_admin_tailscale_ip_validation(tmp_path: Path) -> None:
    deploy_script = _shell_path(ROOT / "deploy.sh")

    # Empty IP must fail
    res = subprocess.run(
        [
            _shell(),
            "-c",
            f'. "{deploy_script}"; MTI_ADMIN_TAILSCALE_IP="" validate_admin_tailscale_ip',
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "MTI_DEPLOY_SOURCE_ONLY": "1"},
        check=False,
    )
    assert res.returncode != 0
    assert "MTI_ADMIN_TAILSCALE_IP" in res.stderr

    # 0.0.0.0 must fail
    res = subprocess.run(
        [
            _shell(),
            "-c",
            f'. "{deploy_script}"; MTI_ADMIN_TAILSCALE_IP="0.0.0.0" validate_admin_tailscale_ip',
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "MTI_DEPLOY_SOURCE_ONLY": "1"},
        check=False,
    )
    assert res.returncode != 0
    assert "0.0.0.0" in res.stderr

    # Valid Tailscale IP must succeed
    res = subprocess.run(
        [
            _shell(),
            "-c",
            f'. "{deploy_script}"; MTI_ADMIN_TAILSCALE_IP="100.64.0.5" validate_admin_tailscale_ip',
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "MTI_DEPLOY_SOURCE_ONLY": "1"},
        check=False,
    )
    assert res.returncode == 0, res.stderr


def test_deploy_install_admin_lifecycle(tmp_path: Path) -> None:
    deploy_script = _shell_path(ROOT / "deploy.sh")
    libexec_dir = tmp_path / "libexec"
    sudoers_dir = tmp_path / "sudoers.d"
    unit_dir = tmp_path / "systemd"
    env_dir = tmp_path / "etc" / "mti-admin"
    for d in (libexec_dir, sudoers_dir, unit_dir, env_dir):
        d.mkdir(parents=True, exist_ok=True)

    fake_systemctl = tmp_path / "systemctl"
    fake_systemctl.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$MTI_TEST_LOG"\n',
        encoding="utf-8",
    )
    fake_systemctl.chmod(0o755)

    fake_visudo = tmp_path / "visudo"
    fake_visudo.write_text(
        "#!/bin/sh\nexit 0\n",
        encoding="utf-8",
    )
    fake_visudo.chmod(0o755)

    log_file = tmp_path / "test.log"

    env = {
        **os.environ,
        "MTI_DEPLOY_SOURCE_ONLY": "1",
        "MTI_DEPLOY_ALLOW_NON_ROOT_TEST": "1",
        "MTI_DEPLOY_CHECKOUT_DIR": _shell_path(ROOT),
        "MTI_ADMIN_TAILSCALE_IP": "100.80.1.2",
        "MTI_DEPLOY_LIBEXEC_DIR": _shell_path(libexec_dir),
        "MTI_DEPLOY_SUDOERS_DIR": _shell_path(sudoers_dir),
        "MTI_DEPLOY_SYSTEMD_UNIT_DIR": _shell_path(unit_dir),
        "MTI_DEPLOY_ADMIN_ENV_DIR": _shell_path(env_dir),
        "MTI_DEPLOY_ADMIN_ENV_FILE": _shell_path(env_dir / "mti-admin.env"),
        "MTI_DEPLOY_ADMIN_WRAPPER_DST": _shell_path(libexec_dir / "mti-admin-privileged"),
        "MTI_DEPLOY_ADMIN_SUDOERS_DST": _shell_path(sudoers_dir / "mti-admin"),
        "MTI_DEPLOY_ADMIN_SERVICE_DST": _shell_path(unit_dir / "mti-admin.service"),
        "MTI_DEPLOY_SYSTEMCTL": _shell_path(fake_systemctl),
        "MTI_DEPLOY_VISUDO_BIN": _shell_path(fake_visudo),
        "MTI_TEST_LOG": _shell_path(log_file),
    }

    cmd = (
        f'. "{deploy_script}"; '
        "require_root_and_checkout() { :; }; "
        "ensure_admin_layout; "
        "install_admin_wrapper; "
        "install_admin_sudoers; "
        "install_admin_service"
    )
    res = subprocess.run(
        [_shell(), "-c", cmd],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert res.returncode == 0, f"STDOUT: {res.stdout}\nSTDERR: {res.stderr}"

    wrapper = libexec_dir / "mti-admin-privileged"
    assert wrapper.is_file()

    sudoers = sudoers_dir / "mti-admin"
    assert sudoers.is_file()

    service = unit_dir / "mti-admin.service"
    assert service.is_file()

    log_content = log_file.read_text(encoding="utf-8")
    assert "daemon-reload" in log_content
    assert "enable --now mti-admin.service" in log_content
