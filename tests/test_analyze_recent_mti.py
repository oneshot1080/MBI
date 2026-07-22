from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from mti_digest.models import ChunkResult, MessageRecord, SynthesisResult
from scripts.analyze_recent_mti import analyze


def message(message_id: int) -> MessageRecord:
    return MessageRecord(
        message_id, datetime(2026, 7, 22, tzinfo=UTC), "Ubuntu LPE vulnerability", None, None, None, None
    )


@pytest.mark.asyncio
async def test_analyze_fetches_requested_recent_messages_and_writes_report(tmp_path: Path, monkeypatch):
    records = (message(10), message(11))
    source = type("Source", (), {"fetch_recent": AsyncMock(return_value=records)})()
    runner = type(
        "Runner",
        (),
        {
            "extract": AsyncMock(return_value=ChunkResult(0, (10, 11), '{"accounts":[]}')),
            "synthesize": AsyncMock(return_value=SynthesisResult((), "No findings", (), (10, 11), ())),
        },
    )()
    monkeypatch.setattr("scripts.analyze_recent_mti.load_config", lambda *_: sample_config())
    output = tmp_path / "recent.md"

    count = await analyze(Path("config.toml"), output, 50, {}, lambda _: source, lambda _: runner)

    assert count == 2
    source.fetch_recent.assert_awaited_once_with(50)
    assert output.is_file()
    assert "- Đã đọc: 2" in output.read_text(encoding="utf-8")


def sample_config():
    from mti_digest.config import load_config

    return load_config(
        Path(__file__).parents[1] / "config" / "mti_digest_rules.toml",
        {
            "MTI_API_ID": "123", "MTI_API_HASH": "hash", "MTI_SOURCE_SESSION": "/tmp/mti.session",
            "MTI_SOURCE_CHANNEL": "mti", "MTI_BOT_TOKEN": "token", "MTI_DESTINATION_CHAT": "-100",
            "MTI_CODEX_BIN": "/usr/bin/codex",
        },
    )
