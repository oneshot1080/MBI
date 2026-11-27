from __future__ import annotations

import json
import shutil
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
    settings_path = profile_dir / "settings.toml"
    settings_text = settings_path.read_text(encoding="utf-8")
    settings_path.write_text(
        settings_text
        + '\n[runtime]\ndatabase = "/var/lib/alpha/alpha-state.sqlite"\n'
        + 'work_directory = "/var/lib/alpha/work"\n'
        + 'report_directory = "/var/lib/alpha/reports"\n'
        + 'lock_directory = "/var/lib/alpha/locks"\n',
        encoding="utf-8",
    )

    config = load_profile_config(profile_dir, ENV)

    assert config.metadata.id == "alpha"
    assert config.runtime.database == Path("/var/lib/alpha/alpha-state.sqlite")
    assert config.components.analyzer == "api"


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
        sp = profiles / profile_id / "settings.toml"
        sp.write_text(
            sp.read_text(encoding="utf-8")
            + '\n[runtime]\ndatabase = "/var/lib/shared/state.sqlite"\n'
            + f'work_directory = "/var/lib/{profile_id}/work"\n'
            + f'report_directory = "/var/lib/{profile_id}/reports"\n'
            + f'lock_directory = "/var/lib/{profile_id}/locks"\n',
            encoding="utf-8",
        )

    with pytest.raises(ConfigError, match="database path is shared"):
        load_platform_inventory(profiles, ENV)


def test_mti_and_sni_resolve_distinct_telegram_sessions() -> None:
    mti = load_profile_config(ROOT / "config/profiles/mti", ENV)
    sni = load_profile_config(ROOT / "config/profiles/sni", ENV)

    assert mti.providers["telegram"]["session"] == ENV["MTI_SOURCE_SESSION"]
    assert sni.providers["telegram"]["session"] == ENV["SNI_SOURCE_SESSION"]
    assert mti.providers["telegram"]["session"] != sni.providers["telegram"]["session"]


def test_realtime_manager_reads_digest_schedule_from_settings_toml(tmp_path: Path) -> None:
    from mbi.runtime.session_realtime import SessionRealtimeManager

    pdir = tmp_path / "mti"
    pdir.mkdir(parents=True)
    (pdir / "settings.toml").write_text(
        '[service]\nmode = "realtime"\ntimezone = "Asia/Ho_Chi_Minh"\n\n'
        '[service.realtime]\ncontinuous = true\ndispatch_policy = "adaptive_debounce"\n'
        'morning_report_at = "08:30"\nevening_report_at = "17:45"\n',
        encoding="utf-8",
    )
    mgr = SessionRealtimeManager(["mti"], {}, config_root=tmp_path)
    assert mgr._resolve_digest_schedule_hm("morning_report_at", 8, 0) == (8, 30)
    assert mgr._resolve_digest_schedule_hm("evening_report_at", 18, 0) == (17, 45)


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
