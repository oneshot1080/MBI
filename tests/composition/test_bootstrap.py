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
