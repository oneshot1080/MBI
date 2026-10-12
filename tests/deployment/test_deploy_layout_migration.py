"""Tests for deploy.sh migrate-layout and rollback-last-layout commands."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[2]


def _shell() -> str:
    discovered = shutil.which("sh")
    if discovered:
        return discovered
    git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
    if git_bash.is_file():
        return str(git_bash)
    import pytest
    pytest.skip("a POSIX shell is required for deploy lifecycle tests")


def _shell_path(path: Path) -> str:
    resolved = path.resolve()
    if os.name == "nt":
        value = resolved.as_posix()
        return f"/{value[0].lower()}{value[2:]}"
    return resolved.as_posix()


def test_rollback_refuses_marker_outside_backup_dir(tmp_path: Path) -> None:
    deploy_script = _shell_path(ROOT / "deploy.sh")
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir(parents=True, exist_ok=True)

    fake_outside_backup = outside_dir / "evil.tar.gz"
    fake_outside_backup.write_text("evil", encoding="utf-8")

    marker_file = tmp_path / "last-layout-backup"
    marker_file.write_text(f"{_shell_path(fake_outside_backup)}\n", encoding="utf-8")

    fake_systemctl = tmp_path / "systemctl"
    fake_systemctl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_systemctl.chmod(0o755)

    env = {
        **os.environ,
        "MBI_DEPLOY_SOURCE_ONLY": "1",
        "MBI_DEPLOY_BACKUP_DIR": _shell_path(backup_dir),
        "MBI_DEPLOY_LAST_LAYOUT_MARKER": _shell_path(marker_file),
        "MBI_DEPLOY_SYSTEMCTL": _shell_path(fake_systemctl),
    }

    cmd = f'. "{deploy_script}"; require_root_and_checkout() {{ :; }}; rollback_last_layout'

    res = subprocess.run(
        [_shell(), "-c", cmd],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert res.returncode != 0
    assert "not inside" in res.stderr


def test_rollback_refuses_missing_marker(tmp_path: Path) -> None:
    deploy_script = _shell_path(ROOT / "deploy.sh")
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    marker_file = tmp_path / "nonexistent-marker"

    fake_systemctl = tmp_path / "systemctl"
    fake_systemctl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_systemctl.chmod(0o755)

    env = {
        **os.environ,
        "MBI_DEPLOY_SOURCE_ONLY": "1",
        "MBI_DEPLOY_BACKUP_DIR": _shell_path(backup_dir),
        "MBI_DEPLOY_LAST_LAYOUT_MARKER": _shell_path(marker_file),
        "MBI_DEPLOY_SYSTEMCTL": _shell_path(fake_systemctl),
    }

    cmd = f'. "{deploy_script}"; require_root_and_checkout() {{ :; }}; rollback_last_layout'

    res = subprocess.run(
        [_shell(), "-c", cmd],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert res.returncode != 0
    assert "No layout backup marker found" in res.stderr


def test_migrate_layout_refuses_active_units(tmp_path: Path) -> None:
    deploy_script = _shell_path(ROOT / "deploy.sh")

    fake_systemctl = tmp_path / "systemctl"
    # Return active (0) when is-active is called
    fake_systemctl.write_text(
        '#!/bin/sh\nif [ "$1" = "is-active" ]; then exit 0; fi\nexit 1\n',
        encoding="utf-8",
    )
    fake_systemctl.chmod(0o755)

    env = {
        **os.environ,
        "MBI_DEPLOY_SOURCE_ONLY": "1",
        "MBI_DEPLOY_SYSTEMCTL": _shell_path(fake_systemctl),
    }

    cmd = f'. "{deploy_script}"; require_root_and_checkout() {{ :; }}; migrate_layout'

    res = subprocess.run(
        [_shell(), "-c", cmd],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert res.returncode != 0
    assert "stop all profile and admin units" in res.stderr
