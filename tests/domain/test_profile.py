"""Tests for the domain ChannelProfile model."""

from __future__ import annotations

from mti_digest.domain.models import ChannelProfile as ExportedChannelProfile
from mti_digest.domain.profile import ChannelProfile


def test_channel_profile_instantiation_and_defaults() -> None:
    profile = ChannelProfile(
        id="test-id",
        name="Test Name",
        domain="Test Domain",
        description="Test Desc",
        status="Active",
        source_type="telegram",
        source_channel="@source",
        destination_chat="@dest",
        analyzer_vendor="codex",
        analyzer_model="gpt-5.6-luna",
        extract_prompt="extract.md",
        synthesize_prompt="synthesize.md",
        ruleset_file="rules.toml",
        config_file="config.toml",
        schedule_active_hours="08:00 - 18:00",
        schedule_interval_minutes=30,
    )
    assert profile.id == "test-id"
    assert profile.name == "Test Name"
    assert profile.domain == "Test Domain"
    assert profile.schedule_interval_minutes == 30


def test_channel_profile_to_dict_and_from_dict() -> None:
    data = {
        "id": "custom",
        "name": "Custom Channel",
        "domain": "Custom Domain",
        "description": "A custom description",
        "status": "Inactive",
        "source_type": "telegram",
        "source_channel": "${CUSTOM_SOURCE}",
        "destination_chat": "${CUSTOM_DEST}",
        "analyzer_vendor": "custom_vendor",
        "analyzer_model": "custom_model",
        "extract_prompt": "custom_extract.md",
        "synthesize_prompt": "custom_synth.md",
        "ruleset_file": "custom_rules.toml",
        "config_file": "custom_config.toml",
        "schedule_active_hours": "09:00 - 17:00",
        "schedule_interval_minutes": 15,
    }
    profile = ChannelProfile.from_dict(data)
    assert profile.id == "custom"
    assert profile.schedule_interval_minutes == 15
    serialized = profile.to_dict()
    assert serialized == data


def test_channel_profile_reexported_in_domain_models() -> None:
    assert ExportedChannelProfile is ChannelProfile
