from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mbi.composition.application import _analysis_policy, build_profile_application
from mbi.configuration.loader import load_profile_config
from mbi.errors import ConfigError

ROOT = Path(__file__).parents[2]
ENV = {
    "MBI_TELEGRAM_API_ID": "1",
    "MBI_TELEGRAM_API_HASH": "hash",
    "EXAMPLE_SOURCE_SESSION": "/tmp/example.session",
    "EXAMPLE_SOURCE_CHANNEL": "source",
    "MBI_TELEGRAM_BOT_TOKEN": "token",
    "EXAMPLE_DESTINATION_CHAT": "-1",
    "MBI_CODEX_BIN": "/usr/bin/codex",
    "MTI_OPENCODE_BIN": "/usr/bin/opencode",
}


def _profile_root(tmp_path: Path) -> Path:
    root = tmp_path / "profiles"
    target = root / "alpha"
    shutil.copytree(ROOT / "config" / "templates" / "profile", target)
    manifest = (target / "profile.toml").read_text(encoding="utf-8")
    (target / "profile.toml").write_text(
        manifest.replace('id = "example"', 'id = "alpha"'), encoding="utf-8"
    )
    runtime_base = str(tmp_path / "alpha").replace("\\", "/")
    settings_path = target / "settings.toml"
    settings_path.write_text(
        settings_path.read_text(encoding="utf-8")
        + f'\n[runtime]\ndatabase = "{runtime_base}/state.sqlite"\n'
        + f'work_directory = "{runtime_base}/work"\n'
        + f'report_directory = "{runtime_base}/reports"\n'
        + f'lock_directory = "{runtime_base}/locks"\n',
        encoding="utf-8",
    )
    return root


def test_application_requires_explicit_profile(tmp_path: Path) -> None:
    app = build_profile_application("alpha", ENV, config_root=_profile_root(tmp_path))

    assert app.profile.id == "alpha"
    assert app.profile_id == "alpha"


def test_application_reads_profile_root_from_environment(tmp_path: Path) -> None:
    root = _profile_root(tmp_path)
    app = build_profile_application("alpha", {**ENV, "MBI_CONFIG_ROOT": str(root)})

    assert app.profile_id == "alpha"


def test_analysis_policy_uses_a_versioned_snapshot_key(tmp_path: Path) -> None:
    root = _profile_root(tmp_path)
    config = load_profile_config(root / "alpha", ENV)

    policy = _analysis_policy(config, config.metadata)

    assert policy.rules_hash != config.bundle_hash


def test_unknown_analyzer_fails_during_composition(tmp_path: Path) -> None:
    root = _profile_root(tmp_path)
    settings_path = root / "alpha" / "settings.toml"
    settings_path.write_text(
        settings_path.read_text(encoding="utf-8")
        + '\n[components]\nsource = "telegram"\nanalyzer = "missing"\nrenderer = "markdown"\n'
        + 'publisher = "telegram"\nstate_store = "sqlite"\nreport_store = "filesystem"\n',
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match=r"(components\.analyzer|unknown analyzer).*missing"):
        build_profile_application("alpha", ENV, config_root=root)
