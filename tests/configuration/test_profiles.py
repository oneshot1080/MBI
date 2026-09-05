"""Unit tests for configuration profiles repository and resolvers."""

from __future__ import annotations

from pathlib import Path

from mti_digest.configuration.profiles import (
    DEFAULT_PROFILES,
    ChannelProfile,
    delete_profile,
    get_profile,
    get_profiles_storage_path,
    load_profiles,
    resolve_channel_value,
    resolve_profile_config_path,
    resolve_profile_ruleset_path,
    save_profiles,
    upsert_profile,
)


def test_load_profiles_fallback_when_file_missing(tmp_path: Path) -> None:
    non_existent = tmp_path / "absent.json"
    profiles = load_profiles(non_existent)
    assert len(profiles) == len(DEFAULT_PROFILES)
    ids = [p.id for p in profiles]
    assert "mti" in ids
    assert "sni" in ids


def test_load_profiles_fallback_when_corrupted(tmp_path: Path) -> None:
    bad_file = tmp_path / "corrupt.json"
    bad_file.write_text("invalid json content!!!", encoding="utf-8")
    profiles = load_profiles(bad_file)
    assert len(profiles) == len(DEFAULT_PROFILES)


def test_save_and_load_profiles_roundtrip(tmp_path: Path) -> None:
    storage = tmp_path / "channel_profiles.json"
    custom = ChannelProfile(
        id="cve_watch",
        name="CVE Watcher",
        domain="Vulnerability Intel",
        description="Tracks newly disclosed zero-days",
        status="Active",
        source_type="telegram",
        source_channel="@cve_feed",
        destination_chat="@cve_alerts",
        analyzer_vendor="codex",
        analyzer_model="gpt-5.6-luna",
        extract_prompt="prompts/extract.md",
        synthesize_prompt="prompts/synth.md",
        ruleset_file="cve_rules.toml",
        config_file="cve_prod.toml",
        schedule_active_hours="00:00 - 23:59",
        schedule_interval_minutes=15,
    )
    save_profiles([custom], storage)
    loaded = load_profiles(storage)
    assert len(loaded) == 1
    assert loaded[0].id == "cve_watch"
    assert loaded[0].schedule_interval_minutes == 15


def test_get_profile_case_insensitive(tmp_path: Path) -> None:
    storage = tmp_path / "channel_profiles.json"
    mti = get_profile("MTI", storage)
    assert mti is not None
    assert mti.id == "mti"

    missing = get_profile("non_existent_profile", storage)
    assert missing is None


def test_upsert_and_delete_profile(tmp_path: Path) -> None:
    storage = tmp_path / "channel_profiles.json"
    profile = ChannelProfile(
        id="temp_channel",
        name="Temp",
        domain="Temp",
        description="Temp",
        status="Active",
        source_type="telegram",
        source_channel="@temp",
        destination_chat="@temp_chat",
        analyzer_vendor="codex",
        analyzer_model="gpt-5.6-luna",
        extract_prompt="ext.md",
        synthesize_prompt="syn.md",
        ruleset_file="rules.toml",
        config_file="conf.toml",
        schedule_active_hours="08:00 - 18:00",
        schedule_interval_minutes=30,
    )
    upsert_profile(profile, storage)
    assert get_profile("temp_channel", storage) is not None

    # Cannot delete core profiles
    assert not delete_profile("mti", storage)
    assert not delete_profile("sni", storage)

    # Can delete custom profile
    assert delete_profile("temp_channel", storage)
    assert get_profile("temp_channel", storage) is None


def test_resolve_channel_value_with_environment_and_fallbacks(monkeypatch: object) -> None:
    # 1. Plain channel string
    assert resolve_channel_value("@custom_feed", "custom") == "@custom_feed"
    assert resolve_channel_value("", "custom") == "Chưa cấu hình"

    # 2. Env variable set
    monkeypatch.setenv("TEST_CHANNEL_VAR", "@live_channel")  # type: ignore[attr-defined]
    assert resolve_channel_value("${TEST_CHANNEL_VAR}", "custom") == "@live_channel"

    # 3. Env variable not set -> friendly fallback based on profile
    monkeypatch.delenv("MTI_SOURCE_CHANNEL", raising=False)  # type: ignore[attr-defined]
    assert resolve_channel_value("${MTI_SOURCE_CHANNEL}", "mti") == "Telegram Intel Feed"

    monkeypatch.delenv("SNI_SOURCE_CHANNEL", raising=False)  # type: ignore[attr-defined]
    assert resolve_channel_value("${SNI_SOURCE_CHANNEL}", "sni") == "Telegram Service Feed"

    assert resolve_channel_value("${UNKNOWN_VAR}", "custom") == "Kênh CUSTOM"


def test_resolve_profile_paths(tmp_path: Path) -> None:
    profile = ChannelProfile(
        id="test",
        name="Test",
        domain="Domain",
        description="Desc",
        status="Active",
        source_type="telegram",
        source_channel="@ch",
        destination_chat="@dest",
        analyzer_vendor="codex",
        analyzer_model="model",
        extract_prompt="extract.md",
        synthesize_prompt="synth.md",
        ruleset_file="custom_rules.toml",
        config_file="custom_prod.toml",
        schedule_active_hours="08:00 - 18:00",
        schedule_interval_minutes=10,
    )
    resolved_config = resolve_profile_config_path(profile, config_root=tmp_path)
    assert resolved_config == tmp_path / "custom_prod.toml"

    resolved_rules = resolve_profile_ruleset_path(profile, config_root=tmp_path)
    assert resolved_rules == tmp_path / "custom_rules.toml"


def test_get_profiles_storage_path(tmp_path: Path) -> None:
    storage_path = get_profiles_storage_path(base_dir=tmp_path)
    assert storage_path == tmp_path / "channel_profiles.json"
