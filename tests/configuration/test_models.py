from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import time
from zoneinfo import ZoneInfo

import pytest

from mti_digest.configuration.models import (
    ApplicationSettings,
    ComponentSettings,
    RealtimeSettings,
    ServiceSettings,
    TriggeredSettings,
)


def test_service_settings_are_immutable() -> None:
    settings = ServiceSettings(
        mode="realtime",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        active_days=(0, 1, 2, 3, 4),
        trigger=TriggeredSettings(
            schedule_type="structured",
            every_minutes=60,
            active_start=time(7),
            active_end=time(18),
            raw_calendar=None,
        ),
        realtime=RealtimeSettings(
            active_start=time(8),
            active_end=time(19),
            overnight_report_at=time(7),
            morning_report_at=time(8),
            dispatch_policy="micro_batch",
            micro_batch_interval_minutes=10,
        ),
    )

    with pytest.raises(FrozenInstanceError):
        settings.mode = "triggered"  # type: ignore[misc]


def test_component_settings_expose_config_selected_implementations() -> None:
    components = ComponentSettings(
        source="telegram",
        analyzer="codex",
        publisher="telegram",
        state_store="filesystem",
    )

    assert components.source == "telegram"
    assert components.analyzer == "codex"


def test_application_settings_keep_bundle_identity_with_runtime_selection() -> None:
    service = ServiceSettings(
        mode="triggered",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        active_days=(0, 1, 2, 3, 4),
        trigger=TriggeredSettings("structured", 60, time(7), time(18), None),
        realtime=RealtimeSettings(
            time(8), time(19), time(7), time(8), "micro_batch", 10
        ),
    )
    settings = ApplicationSettings(
        config_version=1,
        service=service,
        components=ComponentSettings("telegram", "codex", "telegram", "filesystem"),
        bundle_hash="a" * 64,
    )

    assert settings.config_version == 1
    assert settings.service.mode == "triggered"
    assert settings.bundle_hash == "a" * 64
