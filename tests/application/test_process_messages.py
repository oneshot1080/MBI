from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mti_digest.application.process_messages import ProcessMessagesUseCase
from mti_digest.models import MessageRecord


def _message(message_id: int) -> MessageRecord:
    return MessageRecord(message_id, datetime(2026, 7, 20, tzinfo=UTC), "body", None, None, None, None)


@dataclass
class Recorder:
    events: list[str]

    async def analyze(self, messages):
        self.events.append("analyze")
        return "analysis"

    def render(self, analysis, messages):
        self.events.append("render")
        return "report"

    def write(self, report):
        self.events.append("write")
        return Path("report.md")

    async def publish(self, report, path):
        self.events.append("publish")
        return "receipt"

    def commit(self, message_id):
        self.events.append("commit")
        return message_id


@pytest.mark.asyncio
async def test_checkpoint_commits_only_after_publish() -> None:
    recorder = Recorder([])
    use_case = ProcessMessagesUseCase(
        recorder.analyze, recorder.render, recorder.write, recorder.publish, recorder.commit
    )

    outcome = await use_case.execute((_message(11),))

    assert recorder.events == ["analyze", "render", "write", "publish", "commit"]
    assert outcome.checkpoint == 11


@pytest.mark.asyncio
async def test_publish_failure_never_commits() -> None:
    recorder = Recorder([])

    async def fail_publish(report, path):
        recorder.events.append("publish")
        raise RuntimeError("unavailable")

    use_case = ProcessMessagesUseCase(
        recorder.analyze, recorder.render, recorder.write, fail_publish, recorder.commit
    )

    with pytest.raises(RuntimeError, match="unavailable"):
        await use_case.execute((_message(11),))

    assert recorder.events == ["analyze", "render", "write", "publish"]
