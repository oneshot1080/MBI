import sqlite3
from pathlib import Path

import pytest

from mbi.local_runtime import LocalLayout
from scripts.setup_local_snapshot import SnapshotError, seed_snapshot


def _sqlite(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("create table checkpoint (id integer)")


def _snapshot(root: Path) -> Path:
    for profile, state_name in (
        ("mti", "mti-state.sqlite"),
        ("sni", "sni-state.sqlite"),
        ("x-mti-news", "state.sqlite"),
    ):
        _sqlite(root / profile / state_name)
        (root / profile / "telegram.session").write_bytes(b"telegram-session")
    return root


def test_seed_snapshot_maps_all_three_profiles(tmp_path: Path) -> None:
    root = tmp_path / "MTI_LOCAL"
    root.mkdir()
    layout = LocalLayout.from_root(root)

    seed_snapshot(_snapshot(tmp_path / "snapshot"), layout, replace=False)

    assert layout.profile_state_path("mti").exists()
    assert layout.profile_state_path("sni").exists()
    assert layout.profile_state_path("x-mti-news").exists()
    assert layout.profile_session_path("mti").read_bytes() == b"telegram-session"


def test_seed_snapshot_copies_one_shared_session_to_every_profile(tmp_path: Path) -> None:
    root = tmp_path / "MTI_LOCAL"
    root.mkdir()
    layout = LocalLayout.from_root(root)
    snapshot = tmp_path / "snapshot"
    for profile, state_name in (
        ("mti", "mti-state.sqlite"),
        ("sni", "sni-state.sqlite"),
        ("x-mti-news", "state.sqlite"),
    ):
        _sqlite(snapshot / profile / state_name)
    shared_session = tmp_path / "telegram.session"
    shared_session.write_bytes(b"shared-telegram-session")

    seed_snapshot(snapshot, layout, replace=False, shared_session=shared_session)

    assert all(
        layout.profile_session_path(profile).read_bytes() == b"shared-telegram-session"
        for profile in ("mti", "sni", "x-mti-news")
    )


def test_seed_snapshot_refuses_existing_state_without_explicit_restore(tmp_path: Path) -> None:
    root = tmp_path / "MTI_LOCAL"
    root.mkdir()
    layout = LocalLayout.from_root(root)
    layout.profile_state_path("mti").parent.mkdir(parents=True)
    layout.profile_state_path("mti").write_bytes(b"existing")

    with pytest.raises(SnapshotError, match="mti-state.sqlite"):
        seed_snapshot(_snapshot(tmp_path / "snapshot"), layout, replace=False)


def test_setup_powershell_runs_snapshot_as_a_module() -> None:
    wrapper = Path("Setup-Local.ps1").read_text(encoding="utf-8")

    assert '"-m", "scripts.setup_local_snapshot"' in wrapper
