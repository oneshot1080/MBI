"""Unit tests for Channel Profiles management library."""

from __future__ import annotations

from pathlib import Path

from ui._lib.profiles_manager import (
    ChannelProfile,
    delete_profile,
    format_checkpoint_timestamp,
    get_profile,
    get_profile_metrics,
    load_profiles,
    resolve_channel_value,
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
        extract_prompt="mbi/prompts/extract.md",
        synthesize_prompt="mbi/prompts/synthesize.md",
        ruleset_file="profiles/mti/rules.toml",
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
    assert "rules.toml" in mti.ruleset_file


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
        extract_prompt="mbi/prompts/extract.md",
        synthesize_prompt="mbi/prompts/synthesize.md",
        ruleset_file="profiles/mti/rules.toml",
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


def test_get_profile_metrics_resolves_channels_for_discovered_profile(
    monkeypatch: object,
) -> None:
    from mbi.configuration.discovery import load_profile

    root = Path(__file__).parents[2]
    monkeypatch.setenv("MTI_SOURCE_CHANNEL", "@mti_source")  # type: ignore[attr-defined]
    monkeypatch.setenv("MTI_DESTINATION_CHAT", "-100123")  # type: ignore[attr-defined]
    profile = load_profile(root / "config" / "profiles", "mti")

    metrics = get_profile_metrics(profile, root_dir=root)

    assert metrics["effective_source_channel"] == "@mti_source"
    assert metrics["effective_destination_chat"] == "-100123"


def test_resolve_channel_value(monkeypatch: object) -> None:
    # 1. Plain channel string
    assert resolve_channel_value("@custom_feed", "custom") == "@custom_feed"
    assert resolve_channel_value("", "custom") == "Chưa cấu hình"

    # 2. Env variable set
    monkeypatch.setenv("MTI_TEST_CH", "@mti_live_channel")  # type: ignore[attr-defined]
    assert resolve_channel_value("${MTI_TEST_CH}", "mti") == "@mti_live_channel"

    # 3. Env variable not set -> friendly fallback based on profile
    monkeypatch.delenv("MTI_SOURCE_CHANNEL", raising=False)  # type: ignore[attr-defined]
    assert resolve_channel_value("${MTI_SOURCE_CHANNEL}", "mti") == "Telegram Intel Feed"

    monkeypatch.delenv("SNI_SOURCE_CHANNEL", raising=False)  # type: ignore[attr-defined]
    assert resolve_channel_value("${SNI_SOURCE_CHANNEL}", "sni") == "Telegram Service Feed"

    assert resolve_channel_value("${UNKNOWN_VAR}", "other") == "Kênh OTHER"


def test_format_checkpoint_timestamp() -> None:
    assert format_checkpoint_timestamp(None) == "None"
    assert format_checkpoint_timestamp("None") == "None"
    assert format_checkpoint_timestamp("") == "None"
    assert format_checkpoint_timestamp("2026-09-05T00:58:39.123456Z") == "2026-09-05 00:58:39"
    assert format_checkpoint_timestamp("2026-09-05T08:15:30+07:00") == "2026-09-05 08:15:30"


def test_get_profile_metrics_with_state_json(tmp_path: Path, monkeypatch: object) -> None:
    monkeypatch.setenv("MTI_STATE_DIR", str(tmp_path))  # type: ignore[attr-defined]
    state_json = tmp_path / "state.json"
    state_json.write_text(
        '{"last_processed_message_id": 67861, "updated_at": "2026-09-05T00:58:39Z"}',
        encoding="utf-8",
    )

    mti = get_profile("mti")
    assert mti is not None
    metrics = get_profile_metrics(mti)
    assert metrics["checkpoint"] == "#67861"
    assert metrics["checkpoint_time"] == "2026-09-05 00:58:39"


def test_get_profile_metrics_with_sqlite(tmp_path: Path, monkeypatch: object) -> None:
    import sqlite3

    monkeypatch.setenv("MTI_STATE_DIR", str(tmp_path))  # type: ignore[attr-defined]
    db_file = tmp_path / "mti-state.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute(
        "CREATE TABLE checkpoint (singleton INTEGER PRIMARY KEY, message_id INTEGER, updated_at TEXT)"
    )
    conn.execute("INSERT INTO checkpoint VALUES (1, 68000, '2026-09-05T01:00:00Z')")
    conn.commit()
    conn.close()

    mti = get_profile("mti")
    assert mti is not None
    metrics = get_profile_metrics(mti)
    assert metrics["checkpoint"] == "#68000"
    assert metrics["checkpoint_time"] == "2026-09-05 01:00:00"


def test_get_profile_metrics_with_sni_subdir_sqlite(tmp_path: Path, monkeypatch: object) -> None:
    import sqlite3

    monkeypatch.setenv("MTI_STATE_DIR", str(tmp_path))  # type: ignore[attr-defined]
    sni_dir = tmp_path / "sni"
    sni_dir.mkdir()
    db_file = sni_dir / "mti-state.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute(
        "CREATE TABLE checkpoint (singleton INTEGER PRIMARY KEY, message_id INTEGER, updated_at TEXT)"
    )
    conn.execute("INSERT INTO checkpoint VALUES (1, 199575, '2026-09-05T05:10:00Z')")
    conn.commit()
    conn.close()

    sni = get_profile("sni")
    assert sni is not None
    metrics = get_profile_metrics(sni)
    assert metrics["checkpoint"] == "#199575"
    assert metrics["checkpoint_time"] == "2026-09-05 05:10:00"
