import shutil
from pathlib import Path
from unittest.mock import Mock

import pytest

from mbi.local_runtime import (
    LocalLayout,
    check_local_readiness,
    fatal_readiness_errors,
    is_local_bundle,
    prepare_local_environment,
)
from start import server_options


def test_server_uses_configured_port(monkeypatch) -> None:
    monkeypatch.setenv("MBI_PORT", "8601")
    assert server_options() == {"host": "127.0.0.1", "port": 8601}


@pytest.mark.parametrize("port", ["0", "65536", "abc"])
def test_server_rejects_invalid_port(monkeypatch, port) -> None:
    monkeypatch.setenv("MBI_PORT", port)
    with pytest.raises(ValueError, match="MBI_PORT"):
        server_options()


def test_start_preserves_no_realtime(monkeypatch, tmp_path) -> None:
    import uvicorn

    import start

    monkeypatch.setenv("MBI_SESSION_REALTIME", "0")
    monkeypatch.setattr(
        start, "prepare_local_environment", lambda *a: LocalLayout.from_root(tmp_path)
    )
    monkeypatch.setattr(start, "check_local_readiness", lambda *a, **kw: [])
    monkeypatch.setattr(start.sys, "argv", ["start.py"])
    run = Mock()
    monkeypatch.setattr(uvicorn, "run", run)
    assert start.main() == 0
    assert start.os.environ["MBI_SESSION_REALTIME"] == "0"
    run.assert_called_once()


def test_readiness_only_checks_selected_profiles(tmp_path) -> None:
    errors = check_local_readiness(LocalLayout.from_root(tmp_path), {}, profile_ids=("mti",))
    assert any(error.startswith("mti:") for error in errors)
    assert not any(error.startswith(("sni:", "x-mti-news:")) for error in errors)


def test_readiness_unknown_profile_is_actionable(tmp_path) -> None:
    errors = check_local_readiness(LocalLayout.from_root(tmp_path), {}, profile_ids=("../bad",))
    assert any("invalid profile id" in error for error in errors)


def test_layout_uses_only_root_data_paths(tmp_path: Path) -> None:
    layout = LocalLayout.from_root(tmp_path)

    assert layout.data_root == tmp_path / "data"
    assert layout.profile_state_path("mti") == tmp_path / "data" / "mti" / "state.sqlite"
    assert layout.profile_state_path("sni") == tmp_path / "data" / "sni" / "state.sqlite"
    assert (
        layout.profile_state_path("x-mti-news") == tmp_path / "data" / "x-mti-news" / "state.sqlite"
    )


def test_prepare_environment_sets_local_roots_before_app_import(tmp_path: Path) -> None:
    (tmp_path / "config" / "profiles").mkdir(parents=True)
    (tmp_path / "start.py").write_text("")
    tmp_path.rename(tmp_path.parent / "MTI_LOCAL")
    root = tmp_path.parent / "MTI_LOCAL"
    environ: dict[str, str] = {}

    layout = prepare_local_environment(root, environ)

    assert environ["MBI_LOCAL_BUNDLE"] == "1"
    assert is_local_bundle(environ)
    assert not is_local_bundle({})
    assert environ["MBI_LOCAL_ROOT"] == str(root)
    assert environ["MBI_CONFIG_ROOT"] == str(root / "config" / "profiles")
    assert environ["MBI_CONFIG_SOURCE"] == str(root)
    assert environ["MBI_ADMIN_STATE_DIR"] == str(root / "data" / "admin")
    assert environ["MTI_SOURCE_SESSION"] == str(root / "data" / "mti" / "telegram.session")
    assert environ["SNI_SOURCE_SESSION"] == str(root / "data" / "sni" / "telegram.session")
    assert environ["X_MTI_NEWS_SOURCE_SESSION"] == str(
        root / "data" / "x-mti-news" / "telegram.session"
    )
    assert layout.job_store == root / "data" / "admin" / "jobs.sqlite"


def test_readiness_names_every_missing_profile_artifact(tmp_path: Path) -> None:
    root = tmp_path / "MTI_LOCAL"
    root.mkdir()
    layout = LocalLayout.from_root(root)

    errors = check_local_readiness(layout, {"MTI_CODEX_BIN": "codex"})

    assert any("mti" in error and "state.sqlite" in error for error in errors)
    assert any("sni" in error and "telegram.session" in error for error in errors)
    assert any("x-mti-news" in error and "state.sqlite" in error for error in errors)


def test_local_server_is_loopback_only() -> None:
    assert server_options() == {"host": "127.0.0.1", "port": 8501}


def test_readiness_reports_profile_configuration_errors(tmp_path: Path) -> None:
    root = tmp_path / "MTI_LOCAL"
    shutil.copytree(Path("config/profiles"), root / "config" / "profiles")
    layout = LocalLayout.from_root(root)

    errors = check_local_readiness(layout, {"MTI_CODEX_BIN": "codex"})

    assert any(error.startswith("mti: invalid profile configuration:") for error in errors)


def test_only_missing_environment_file_blocks_console_startup() -> None:
    errors = ["missing .env", "sni: missing telegram.session"]

    assert fatal_readiness_errors(errors) == ["missing .env"]
    assert fatal_readiness_errors(["sni: missing telegram.session"]) == []


def _write_profile_models_toml(root: Path, *, enabled: bool) -> None:
    profile_dir = root / "config" / "profiles" / "mti"
    profile_dir.mkdir(parents=True, exist_ok=True)
    (profile_dir / "models.toml").write_text(
        "[gatekeeper]\n"
        f"enabled = {str(enabled).lower()}\n"
        'onnx_model_path = "models/gatekeeper/x.onnx"\n'
        'tokenizer_path = "models/gatekeeper/tok.json"\n'
        'classifier_path = "models/gatekeeper/cls.json"\n',
        encoding="utf-8",
    )


def test_readiness_reports_enabled_gatekeeper_without_model_files(tmp_path: Path) -> None:
    _write_profile_models_toml(tmp_path, enabled=True)

    errors = check_local_readiness(LocalLayout.from_root(tmp_path), {}, profile_ids=("mti",))

    assert any("gatekeeper onnx model missing" in error for error in errors)


def test_readiness_ignores_disabled_gatekeeper(tmp_path: Path) -> None:
    _write_profile_models_toml(tmp_path, enabled=False)

    errors = check_local_readiness(LocalLayout.from_root(tmp_path), {}, profile_ids=("mti",))

    assert not any("gatekeeper" in error for error in errors)
