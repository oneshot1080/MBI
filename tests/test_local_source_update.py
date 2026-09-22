from pathlib import Path

import pytest

from scripts.update_local_source import LocalUpdateError, sync_local_source


def test_source_update_copies_code_but_never_protected_local_state(tmp_path: Path) -> None:
    source, destination = tmp_path / "source", tmp_path / "destination"
    (source / "mbi").mkdir(parents=True)
    (source / "mbi" / "marker.py").write_text("MARKER = 1\n")
    (source / "data").mkdir()
    (source / "data" / "secret.sqlite").write_text("do-not-copy")
    (destination / "data").mkdir(parents=True)
    (destination / "data" / "state.sqlite").write_text("keep")
    (destination / ".git").mkdir()

    sync_local_source(source, destination, is_dirty=lambda _: False)

    assert (destination / "mbi" / "marker.py").read_text() == "MARKER = 1\n"
    assert (destination / "data" / "state.sqlite").read_text() == "keep"
    assert not (destination / "data" / "secret.sqlite").exists()


def test_source_update_refuses_dirty_destination(tmp_path: Path) -> None:
    source, destination = tmp_path / "source", tmp_path / "destination"
    source.mkdir()
    destination.mkdir()
    (destination / ".git").mkdir()

    with pytest.raises(LocalUpdateError, match="dirty"):
        sync_local_source(source, destination, is_dirty=lambda _: True)


def test_source_update_preserves_local_runtime_configuration(tmp_path: Path) -> None:
    source, destination = tmp_path / "source", tmp_path / "destination"
    (source / "config" / "profiles" / "mti").mkdir(parents=True)
    (source / "config" / "profiles" / "mti" / "rules.toml").write_text("rules = []\n")
    (source / "config" / "profiles" / "mti" / "runtime.toml").write_text('database = "/var/lib/mti.sqlite"\n')
    (destination / "config" / "profiles" / "mti").mkdir(parents=True)
    (destination / "config" / "profiles" / "mti" / "runtime.toml").write_text('database = "D:/MTI_LOCAL/data/mti/mti-state.sqlite"\n')
    (destination / ".git").mkdir()

    sync_local_source(source, destination, is_dirty=lambda _: False)

    assert (destination / "config" / "profiles" / "mti" / "rules.toml").exists()
    assert "D:/MTI_LOCAL" in (destination / "config" / "profiles" / "mti" / "runtime.toml").read_text()
