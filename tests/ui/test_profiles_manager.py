"""Unit tests for Channel Profiles management library."""

from __future__ import annotations

from pathlib import Path

from ui._lib.profiles_manager import (
    ChannelProfile,
    delete_profile,
    get_profile,
    get_profile_metrics,
    load_profiles,
    save_profiles,
    upsert_profile,
)


def test_load_default_profiles_when_storage_missing(tmp_path: Path) -> None:
    non_existent = tmp_path / "missing.json"
    profiles = load_profiles(non_existent)
    assert len(profiles) >= 2
    ids = [p.id for p in profiles]
    assert "mti" in ids
    assert "sni" in ids


def test_save_and_load_profiles(tmp_path: Path) -> None:
    storage = tmp_path / "channel_profiles.json"
    custom = ChannelProfile(
        id="test_channel",
        name="Test Channel",
        domain="Test Domain",
        description="Description of test channel",
        status="Active",
        source_type="telegram",
        source_channel="@test_channel",
        destination_chat="@test_dest",
        analyzer_vendor="codex",
        analyzer_model="gpt-5.6-luna",
        extract_prompt="mti_digest/prompts/extract.md",
        synthesize_prompt="mti_digest/prompts/synthesize.md",
        ruleset_file="mti_digest_rules.toml",
        config_file="production.toml",
        schedule_active_hours="07:00 - 18:00",
        schedule_interval_minutes=30,
    )
    save_profiles([custom], storage)
    loaded = load_profiles(storage)
    assert len(loaded) == 1
    assert loaded[0].id == "test_channel"
    assert loaded[0].schedule_interval_minutes == 30


def test_get_profile(tmp_path: Path) -> None:
    storage = tmp_path / "channel_profiles.json"
    mti = get_profile("mti", storage)
    assert mti is not None
    assert mti.id == "mti"
    assert "mti_digest_rules.toml" in mti.ruleset_file


def test_upsert_and_delete_profile(tmp_path: Path) -> None:
    storage = tmp_path / "channel_profiles.json"
    custom = ChannelProfile(
        id="custom_ops",
        name="Custom Ops",
        domain="Ops",
        description="Custom ops",
        status="Active",
        source_type="telegram",
        source_channel="@custom",
        destination_chat="@dest",
        analyzer_vendor="opencode",
        analyzer_model="llama3",
        extract_prompt="mti_digest/prompts/extract.md",
        synthesize_prompt="mti_digest/prompts/synthesize.md",
        ruleset_file="mti_digest_rules.toml",
        config_file="production.toml",
        schedule_active_hours="08:00 - 17:00",
        schedule_interval_minutes=15,
    )
    upsert_profile(custom, storage)
    assert get_profile("custom_ops", storage) is not None

    # Cannot delete default profile
    assert not delete_profile("mti", storage)
    assert not delete_profile("sni", storage)

    # Can delete custom profile
    assert delete_profile("custom_ops", storage)
    assert get_profile("custom_ops", storage) is None


def test_get_profile_metrics() -> None:
    mti = get_profile("mti")
    assert mti is not None
    metrics = get_profile_metrics(mti)
    assert metrics["rules_count"] > 0
    assert metrics["extract_prompt_exists"] is True
    assert metrics["synthesize_prompt_exists"] is True
