from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from mbi.adapters.source.telegram import TelegramMessageSource
from mbi.composition.application import build_profile_application


def test_bootstrap_builds_the_selected_object_graph(
    profile_root: Path, profile_environment: dict[str, str]
) -> None:
    application = build_profile_application(
        "alpha", profile_environment, config_root=profile_root
    )

    assert application.config.components.source == "telegram"
    assert application._state_dir == application.config.runtime.lock_directory


@pytest.mark.asyncio
async def test_reset_checkpoint_to_latest(
    profile_root: Path,
    profile_environment: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = build_profile_application(
        "alpha", profile_environment, config_root=profile_root
    )
    latest = AsyncMock(return_value=12345)
    monkeypatch.setattr(TelegramMessageSource, "latest_message_id", latest)

    previous, new_checkpoint = await application.reset_checkpoint_to_latest()

    assert (previous, new_checkpoint) == (0, 12345)
    latest.return_value = 12399
    assert await application.reset_checkpoint_to_latest() == (12345, 12399)
