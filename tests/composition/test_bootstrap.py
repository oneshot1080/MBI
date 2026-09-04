from __future__ import annotations

from pathlib import Path

import pytest

from mti_digest.composition.application import build_application


def test_bootstrap_builds_the_selected_object_graph(tmp_path: Path) -> None:
    application = build_application(
        Path("config/production.toml"),
        {
            "MTI_API_ID": "1",
            "MTI_API_HASH": "hash",
            "MTI_SOURCE_SESSION": "session",
            "MTI_SOURCE_CHANNEL": "source",
            "MTI_BOT_TOKEN": "token",
            "MTI_DESTINATION_CHAT": "1",
            "MTI_CODEX_BIN": "codex",
        },
        state_dir=tmp_path,
    )

    assert application.config.components.source == "telegram"
    assert application._state_dir == tmp_path


def test_bootstrap_uses_the_state_directory_owned_by_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "mti_digest.adapters.state.sqlite_store.SQLiteOperationalStore.initialize",
        lambda self: None,
    )
    application = build_application(
        Path("config/production.toml"),
        {
            "MTI_API_ID": "1",
            "MTI_API_HASH": "hash",
            "MTI_SOURCE_SESSION": "session",
            "MTI_SOURCE_CHANNEL": "source",
            "MTI_BOT_TOKEN": "token",
            "MTI_DESTINATION_CHAT": "1",
            "MTI_CODEX_BIN": "codex",
        },
    )

    assert application._state_dir == Path("/var/lib/mti-digest")


@pytest.mark.asyncio
async def test_reset_checkpoint_to_latest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock

    from mti_digest.adapters.source.telegram import TelegramMessageSource

    application = build_application(
        Path("config/production.toml"),
        {
            "MTI_API_ID": "1",
            "MTI_API_HASH": "hash",
            "MTI_SOURCE_SESSION": "session",
            "MTI_SOURCE_CHANNEL": "source",
            "MTI_BOT_TOKEN": "token",
            "MTI_DESTINATION_CHAT": "1",
            "MTI_CODEX_BIN": "codex",
        },
        state_dir=tmp_path,
    )
    mock_latest = AsyncMock(return_value=12345)
    monkeypatch.setattr(TelegramMessageSource, "latest_message_id", mock_latest)
    previous, new_cp = await application.reset_checkpoint_to_latest()
    assert previous == 0
    assert new_cp == 12345
    assert application.current_checkpoint().last_processed_message_id == 12345

    # advancing again with existing checkpoint
    mock_latest.return_value = 12399
    previous, new_cp = await application.reset_checkpoint_to_latest()
    assert previous == 12345
    assert new_cp == 12399
    assert application.current_checkpoint().last_processed_message_id == 12399
