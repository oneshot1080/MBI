from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from mti_digest.domain.models import Message
from mti_digest.errors import SourceError
from scripts.export_unread_mti import export, load_environment, render_markdown


def message(message_id: int) -> Message:
    return Message(
        id=message_id,
        timestamp=datetime(2026, 7, 22, 1, 2, tzinfo=UTC),
        text=f"message {message_id}",
        url=f"https://t.me/mti/{message_id}",
        media_type="photo",
        reply_to_id=3,
        forwarded_from="MTI Source",
    )


def test_render_markdown_includes_metadata_and_raw_text() -> None:
    output = render_markdown((message(5),), datetime(2026, 7, 22, 1, 2, tzinfo=UTC))

    assert output.startswith("# Unread MTI Messages\n")
    assert "Generated: 2026-07-22T01:02:00+00:00" in output
    assert "## Message 5" in output
    assert "https://t.me/mti/5" in output
    assert "message 5" in output


def test_render_markdown_reports_empty_input() -> None:
    output = render_markdown((), datetime(2026, 7, 22, tzinfo=UTC))

    assert "No unread messages found." in output


def test_load_environment_reads_dotenv_and_preserves_process_values(tmp_path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        '# comment\nFROM_FILE=loaded\nQUOTED="quoted value"\nEXPORTED=exported\n',
        encoding="utf-8",
    )

    environment = load_environment(dotenv, {"FROM_FILE": "process", "EXISTING": "kept"})

    assert environment["FROM_FILE"] == "process"
    assert environment["QUOTED"] == "quoted value"
    assert environment["EXPORTED"] == "exported"
    assert environment["EXISTING"] == "kept"


def test_export_script_can_show_help_when_invoked_directly() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/export_unread_mti.py", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--output" in result.stdout


@pytest.mark.asyncio
async def test_export_writes_only_after_successful_fetch(tmp_path, monkeypatch) -> None:
    source = Mock()
    source.fetch_unread = AsyncMock(return_value=(message(5),))
    monkeypatch.setattr(
        "scripts.export_unread_mti.load_production_config",
        lambda _path, _environ: SimpleNamespace(providers=SimpleNamespace(telegram=object())),
    )
    output = tmp_path / "unread.md"

    result = await export(
        Path("config.toml"),
        output,
        {},
        lambda _config: source,
        lambda: datetime(2026, 7, 22, tzinfo=UTC),
    )

    assert result == 0
    assert "Message 5" in output.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_export_passes_telegram_config_to_source_factory(tmp_path, monkeypatch) -> None:
    telegram_config = object()
    app_config = SimpleNamespace(providers=SimpleNamespace(telegram=telegram_config))
    source = Mock()
    source.fetch_unread = AsyncMock(return_value=())
    seen: list[object] = []
    monkeypatch.setattr(
        "scripts.export_unread_mti.load_production_config", lambda _path, _environ: app_config
    )
    output = tmp_path / "unread.md"

    await export(Path("config.toml"), output, {}, lambda config: seen.append(config) or source)

    assert seen == [telegram_config]


@pytest.mark.asyncio
async def test_export_does_not_create_output_when_fetch_fails(tmp_path, monkeypatch) -> None:
    source = Mock()
    source.fetch_unread = AsyncMock(side_effect=SourceError("offline"))
    monkeypatch.setattr(
        "scripts.export_unread_mti.load_production_config",
        lambda _path, _environ: SimpleNamespace(providers=SimpleNamespace(telegram=object())),
    )
    output = tmp_path / "unread.md"

    with pytest.raises(SourceError):
        await export(
            Path("config.toml"),
            output,
            {},
            lambda _config: source,
            lambda: datetime(2026, 7, 22, tzinfo=UTC),
        )

    assert not output.exists()
