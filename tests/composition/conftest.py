from __future__ import annotations

import shutil
from pathlib import Path

import pytest


@pytest.fixture
def profile_environment() -> dict[str, str]:
    return {
        "MBI_TELEGRAM_API_ID": "1",
        "MBI_TELEGRAM_API_HASH": "hash",
        "EXAMPLE_SOURCE_SESSION": "/tmp/example.session",
        "EXAMPLE_SOURCE_CHANNEL": "source",
        "MBI_TELEGRAM_BOT_TOKEN": "token",
        "EXAMPLE_DESTINATION_CHAT": "-1",
        "MBI_CODEX_BIN": "/usr/bin/codex",
        "MTI_OPENCODE_BIN": "/usr/bin/opencode",
    }


@pytest.fixture
def profile_root(tmp_path: Path) -> Path:
    root = tmp_path / "profiles"
    target = root / "alpha"
    template = Path(__file__).parents[2] / "config" / "templates" / "profile"
    shutil.copytree(template, target)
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
