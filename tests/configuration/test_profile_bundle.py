from __future__ import annotations

import shutil
import json
from pathlib import Path

import pytest

from mbi.configuration.loader import load_platform_inventory, load_profile_config
from mbi.errors import ConfigError

ROOT = Path(__file__).parents[2]
ENV = {
    "MTI_API_ID": "1",
    "MTI_API_HASH": "hash",
    "MTI_SOURCE_SESSION": "/tmp/source.session",
    "SNI_SOURCE_SESSION": "/tmp/service.session",
    "MTI_SOURCE_CHANNEL": "source",
    "SNI_SOURCE_CHANNEL": "service-source",
    "MTI_BOT_TOKEN": "token",
    "MTI_DESTINATION_CHAT": "-1",
    "SNI_DESTINATION_CHAT": "-2",
    "MTI_CODEX_BIN": "/usr/bin/codex",
}


def test_profile_bundle_loads_without_parent_defaults(tmp_path: Path) -> None:
    profile_dir = tmp_path / "alpha"
    shutil.copytree(ROOT / "config" / "profiles" / "mti", profile_dir)
    manifest = (profile_dir / "profile.toml").read_text(encoding="utf-8")
    (profile_dir / "profile.toml").write_text(
        manifest.replace('id = "mti"', 'id = "alpha"'), encoding="utf-8"
    )
    runtime = (profile_dir / "runtime.toml").read_text(encoding="utf-8")
    import re
    (profile_dir / "runtime.toml").write_text(
        re.sub(r'database\s*=\s*".*?"', 'database = "/var/lib/alpha/alpha-state.sqlite"', runtime),
        encoding="utf-8",
    )

    config = load_profile_config(profile_dir, ENV)

    assert config.metadata.id == "alpha"
    assert config.runtime.database == Path("/var/lib/alpha/alpha-state.sqlite")


def test_profile_loading_rejects_invalid_summary_metadata(tmp_path: Path) -> None:
    profile_dir = tmp_path / "alpha"
    shutil.copytree(ROOT / "config" / "profiles" / "mti", profile_dir)
    manifest_path = profile_dir / "profile.toml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8").replace('id = "mti"', 'id = "alpha"'),
        encoding="utf-8",
    )
    schema_path = profile_dir / "schemas" / "synthesis.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    schema["x-mbi-summary"]["fields"].append("subject")
    schema_path.write_text(json.dumps(schema), encoding="utf-8")

    with pytest.raises(ConfigError, match="duplicate"):
        load_profile_config(profile_dir, ENV)


def test_enabled_profiles_cannot_share_database_path(tmp_path: Path) -> None:
    profiles = tmp_path / "profiles"
    shutil.copytree(ROOT / "config" / "profiles" / "mti", profiles / "alpha")
    shutil.copytree(ROOT / "config" / "profiles" / "mti", profiles / "beta")
    for profile_id in ("alpha", "beta"):
        manifest_path = profiles / profile_id / "profile.toml"
        manifest = manifest_path.read_text(encoding="utf-8")
        manifest_path.write_text(
            manifest.replace('id = "mti"', f'id = "{profile_id}"'), encoding="utf-8"
        )

    with pytest.raises(ConfigError, match="database path is shared"):
        load_platform_inventory(profiles, ENV)


def test_mti_and_sni_resolve_distinct_telegram_sessions() -> None:
    mti = load_profile_config(ROOT / "config/profiles/mti", ENV)
    sni = load_profile_config(ROOT / "config/profiles/sni", ENV)

    assert mti.providers["telegram"]["session"] == ENV["MTI_SOURCE_SESSION"]
    assert sni.providers["telegram"]["session"] == ENV["SNI_SOURCE_SESSION"]
    assert mti.providers["telegram"]["session"] != sni.providers["telegram"]["session"]


def test_neutral_profile_template_is_complete(tmp_path: Path) -> None:
    profile_dir = tmp_path / "example"
    shutil.copytree(ROOT / "config" / "templates" / "profile", profile_dir)
    environment = ENV | {
        "MBI_TELEGRAM_API_ID": "1",
        "MBI_TELEGRAM_API_HASH": "hash",
        "EXAMPLE_SOURCE_SESSION": "/tmp/example.session",
        "EXAMPLE_SOURCE_CHANNEL": "source",
        "MBI_TELEGRAM_BOT_TOKEN": "token",
        "EXAMPLE_DESTINATION_CHAT": "-1",
        "MBI_CODEX_BIN": "/usr/bin/codex",
        "MTI_OPENCODE_BIN": "/usr/bin/opencode",
    }

    config = load_profile_config(profile_dir, environment)

    assert config.metadata.id == "example"
    assert config.metadata.enabled is False
