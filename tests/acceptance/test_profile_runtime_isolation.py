from __future__ import annotations

import shutil
from pathlib import Path

from mbi.composition.application import build_profile_application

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


def _write_profile(root: Path, profile_id: str, runtime_root: Path) -> None:
    target = root / profile_id
    shutil.copytree(ROOT / "config" / "templates" / "profile", target)
    manifest = (target / "profile.toml").read_text(encoding="utf-8")
    (target / "profile.toml").write_text(
        manifest.replace('id = "example"', f'id = "{profile_id}"'), encoding="utf-8"
    )
    settings_path = target / "settings.toml"
    settings_path.write_text(
        settings_path.read_text(encoding="utf-8")
        + f'\n[runtime]\ndatabase = "{runtime_root.as_posix()}/{profile_id}-state.sqlite"\n'
        + f'work_directory = "{runtime_root.as_posix()}/work"\n'
        + f'report_directory = "{runtime_root.as_posix()}/reports"\n'
        + f'lock_directory = "{runtime_root.as_posix()}/locks"\n',
        encoding="utf-8",
    )


def test_profiles_use_only_their_configured_runtime_paths(tmp_path: Path) -> None:
    profiles = tmp_path / "profiles"
    _write_profile(profiles, "alpha", tmp_path / "alpha")
    _write_profile(profiles, "beta", tmp_path / "beta")

    alpha = build_profile_application("alpha", ENV, config_root=profiles)
    beta = build_profile_application("beta", ENV, config_root=profiles)

    assert alpha.config.runtime.database.exists()
    assert beta.config.runtime.database.exists()
    assert alpha.config.runtime.database != beta.config.runtime.database
    assert alpha.config.runtime.lock_directory != beta.config.runtime.lock_directory
    assert not (alpha.config.runtime.database.parent / "mti-state.sqlite").exists()
    assert not (beta.config.runtime.database.parent / "mti-state.sqlite").exists()
