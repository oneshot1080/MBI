import os
import shutil
import subprocess

import pytest
from pathlib import Path


def test_powershell_launcher_preserves_console_only_port_and_skips_browser(tmp_path):
    if not shutil.which("powershell"):
        pytest.skip("PowerShell unavailable; launcher is Windows-only")
    launcher = tmp_path / "Start-MBI.ps1"
    shutil.copy2(Path("Start-MBI.ps1"), launcher)
    (tmp_path / ".env").write_text("MBI_PORT=8601\n")
    path = str(launcher).replace("'", "''")
    command = (
        "function uv { Write-Output ('RESULT:' + $env:MBI_SESSION_REALTIME + ':' + $env:MBI_PORT) }; function Start-Job { throw 'Unexpected browser job' }; & '"
        + path
        + "' -NoBrowser -NoRealtime"
    )
    environment = dict(os.environ)
    environment.pop("MBI_PORT", None)
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        env=environment,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert "RESULT:0:8601" in result.stdout


def test_powershell_invalid_port_does_not_start_runner(tmp_path):
    if not shutil.which("powershell"):
        pytest.skip("PowerShell unavailable; launcher is Windows-only")
    launcher = tmp_path / "Start-MBI.ps1"
    shutil.copy2(Path("Start-MBI.ps1"), launcher)
    (tmp_path / ".env").write_text("MBI_PORT=65536\n")
    path = str(launcher).replace("'", "''")
    command = "function uv { throw 'Runner should not start' }; & '" + path + "' -NoBrowser"
    environment = dict(os.environ)
    environment.pop("MBI_PORT", None)
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        env=environment,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert result.returncode != 0
    assert "MBI_PORT" in result.stderr
    assert "Runner should not start" not in result.stderr
