from __future__ import annotations

import subprocess

import pytest

from mbi_api.profile_transactions import ConfigTransactionError, ProfileConfigTransaction


def test_deactivate_profile_units_stops_active_and_disables_enabled_units(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    monkeypatch.setattr("mbi_api.profile_transactions.shutil.which", lambda _: "/bin/systemctl")

    def fake_run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(tuple(argv))
        action = argv[1]
        if action == "is-active":
            return subprocess.CompletedProcess(argv, 0 if argv[2].endswith(".service") else 3)
        if action == "is-enabled":
            return subprocess.CompletedProcess(argv, 0)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr("mbi_api.profile_transactions.subprocess.run", fake_run)

    ProfileConfigTransaction()._deactivate_profile_units("alpha")

    assert ("/bin/systemctl", "stop", "mbi-alpha.service") in calls
    assert ("/bin/systemctl", "disable", "mbi-alpha.service") in calls
    assert ("/bin/systemctl", "disable", "mbi-alpha.timer") in calls


def test_deactivate_profile_units_aborts_when_stop_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mbi_api.profile_transactions.shutil.which", lambda _: "/bin/systemctl")

    def fake_run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if argv[1] == "is-active":
            return subprocess.CompletedProcess(argv, 0)
        if argv[1] == "stop":
            return subprocess.CompletedProcess(argv, 1, stderr="stop failed")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr("mbi_api.profile_transactions.subprocess.run", fake_run)

    with pytest.raises(ConfigTransactionError, match="stop"):
        ProfileConfigTransaction()._deactivate_profile_units("alpha")
