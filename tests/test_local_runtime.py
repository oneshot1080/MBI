import shutil
from pathlib import Path

from mbi.local_runtime import (
    LocalLayout,
    check_local_readiness,
    is_windows_local_artifact,
    prepare_local_environment,
)
from start import server_options


def test_layout_uses_only_root_data_paths(tmp_path: Path) -> None:
    layout = LocalLayout.from_root(tmp_path)

    assert layout.data_root == tmp_path / "data"
    assert layout.profile_state_path("mti") == tmp_path / "data" / "mti" / "mti-state.sqlite"
    assert layout.profile_state_path("sni") == tmp_path / "data" / "sni" / "sni-state.sqlite"
    assert layout.profile_state_path("x-mti-news") == tmp_path / "data" / "x-mti-news" / "state.sqlite"


def test_prepare_environment_sets_local_roots_before_app_import(tmp_path: Path) -> None:
    (tmp_path / "config" / "profiles").mkdir(parents=True)
    (tmp_path / "start.py").write_text("")
    tmp_path.rename(tmp_path.parent / "MTI_LOCAL")
    root = tmp_path.parent / "MTI_LOCAL"
    environ: dict[str, str] = {}

    layout = prepare_local_environment(root, environ)

    assert environ["MBI_LOCAL_WINDOWS"] == "1"
    assert environ["MBI_LOCAL_ROOT"] == str(root)
    assert environ["MBI_CONFIG_ROOT"] == str(root / "config" / "profiles")
    assert environ["MBI_CONFIG_SOURCE"] == str(root)
    assert environ["MBI_ADMIN_STATE_DIR"] == str(root / "data" / "admin")
    assert layout.job_store == root / "data" / "admin" / "jobs.sqlite"


def test_readiness_names_every_missing_profile_artifact(tmp_path: Path) -> None:
    root = tmp_path / "MTI_LOCAL"
    root.mkdir()
    layout = LocalLayout.from_root(root)

    errors = check_local_readiness(layout, {"MTI_CODEX_BIN": "codex"})

    assert any("mti" in error and "mti-state.sqlite" in error for error in errors)
    assert any("sni" in error and "telegram.session" in error for error in errors)
    assert any("x-mti-news" in error and "state.sqlite" in error for error in errors)


def test_windows_analyzer_bypass_requires_local_data_root(tmp_path: Path) -> None:
    root = tmp_path / "MTI_LOCAL"
    environment = {"MBI_LOCAL_WINDOWS": "1", "MBI_LOCAL_ROOT": str(root)}

    assert is_windows_local_artifact(root / "data" / "mti" / "work", environment, "nt")
    assert not is_windows_local_artifact(root / "reports", environment, "nt")
    assert not is_windows_local_artifact(root / "data" / "mti", {}, "nt")
    assert not is_windows_local_artifact(root / "data" / "mti", environment, "posix")


def test_local_server_is_loopback_only() -> None:
    assert server_options() == {"host": "127.0.0.1", "port": 8501}


def test_readiness_reports_profile_configuration_errors(tmp_path: Path) -> None:
    root = tmp_path / "MTI_LOCAL"
    shutil.copytree(Path("config/profiles"), root / "config" / "profiles")
    layout = LocalLayout.from_root(root)

    errors = check_local_readiness(layout, {"MTI_CODEX_BIN": "codex"})

    assert any(error.startswith("mti: invalid profile configuration:") for error in errors)
