from __future__ import annotations

import shutil
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from mbi_api.profile_transactions import (
    ConfigTransactionError,
    ProfileConfigTransaction,
    create_profile_config_transaction,
)


def test_new_local_profile_has_windows_runtime_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shutil.copytree(Path("config/templates/profile"), tmp_path / "config/templates/profile")
    tx = ProfileConfigTransaction(tmp_path, {"MBI_LOCAL_WINDOWS": "1", "MBI_LOCAL_ROOT": str(tmp_path)})
    monkeypatch.setattr(tx, "_run_git", lambda *a: "abc")
    monkeypatch.setattr("mbi_api.profile_transactions.load_profile_config", lambda *a: SimpleNamespace(bundle_hash="hash"))
    monkeypatch.setattr("mbi_api.profile_transactions.append_audit_event", lambda *a: None)
    tx.create_profile("alpha", "Alpha", "Threat", "Test")
    runtime = tomllib.loads((tmp_path / "config/profiles/alpha/runtime.toml").read_text())["runtime"]
    assert Path(runtime["database"]) == tmp_path / "data/alpha/state.sqlite"
    assert Path(runtime["work_directory"]) == tmp_path / "data/alpha/work"
    providers = tomllib.loads((tmp_path / "config/profiles/alpha/providers.toml").read_text())["providers"]
    assert Path(providers["codex"]["runtime_directory"]) == tmp_path / "data/providers/codex"
    assert providers["telegram"]["session"] == "${ALPHA_SOURCE_SESSION}"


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


def test_transaction_factory_returns_profile_config_transaction() -> None:
    tx = create_profile_config_transaction()
    assert isinstance(tx, ProfileConfigTransaction)


def test_profile_transaction_commit_and_create_without_git(tmp_path: Path) -> None:
    shutil.copytree(Path("config/templates/profile"), tmp_path / "config/templates/profile")
    tx = ProfileConfigTransaction(tmp_path, {"MBI_LOCAL_WINDOWS": "1", "MBI_LOCAL_ROOT": str(tmp_path)})
    commit_hash, bundle_hash = tx.create_profile("beta", "Beta", "Threat", "Test Beta")
    assert commit_hash == bundle_hash[:12]
    assert (tmp_path / "config/profiles/beta/profile.toml").is_file()

    beta_service = (tmp_path / "config/profiles/beta/service.toml").read_text(encoding="utf-8")
    assert "[service]" in beta_service
