from pathlib import Path

import pytest

from scripts.update_local_source import LocalUpdateError, sync_local_source


def test_dry_run_preserves_config_and_lists_conflicts(tmp_path):
    from scripts.update_local_source import plan_local_source_update

    source, destination = tmp_path / "source", tmp_path / "destination"
    for root in (source, destination):
        (root / "config").mkdir(parents=True)
    (destination / ".git").mkdir()
    (source / "config" / "platform.toml").write_text("new")
    (destination / "config" / "platform.toml").write_text("local")
    (source / "start.py").write_text("new launcher")
    manifest = plan_local_source_update(source, destination, is_dirty=lambda _: False)
    assert {row["path"]: row["action"] for row in manifest} == {
        "config/platform.toml": "conflict",
        "start.py": "copy",
    }
    assert not (destination / "start.py").exists()
    sync_local_source(source, destination, is_dirty=lambda _: False)
    assert (destination / "config" / "platform.toml").read_text() == "local"


def test_update_rejects_symlink_outside_destination(tmp_path):
    from scripts.update_local_source import plan_local_source_update

    source, destination = tmp_path / "source", tmp_path / "destination"
    source.mkdir()
    (destination / ".git").mkdir(parents=True)
    (source / "start.py").write_text("launcher")
    outside = tmp_path / "outside.py"
    outside.write_text("keep")
    try:
        (destination / "start.py").symlink_to(outside)
    except OSError:
        pytest.skip("symlink privilege unavailable")
    with pytest.raises(LocalUpdateError, match="outside"):
        plan_local_source_update(source, destination, is_dirty=lambda _: False)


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
    (source / "config" / "profiles" / "mti" / "runtime.toml").write_text(
        'database = "/var/lib/mti.sqlite"\n'
    )
    (destination / "config" / "profiles" / "mti").mkdir(parents=True)
    (destination / "config" / "profiles" / "mti" / "runtime.toml").write_text(
        'database = "D:/MTI_LOCAL/data/mti/mti-state.sqlite"\n'
    )
    (destination / ".git").mkdir()

    sync_local_source(source, destination, is_dirty=lambda _: False)

    assert (destination / "config" / "profiles" / "mti" / "rules.toml").exists()
    assert (
        "D:/MTI_LOCAL" in (destination / "config" / "profiles" / "mti" / "runtime.toml").read_text()
    )
