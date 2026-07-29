from __future__ import annotations

from pathlib import Path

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
    assert type(application.source).__name__ == "TelegramMessageSource"
    assert application.checkpoints.state_dir == tmp_path
