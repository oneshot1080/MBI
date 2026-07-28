from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from mti_digest.application.ports import MessageSource, RealtimeMessageSource
from mti_digest.domain.models import Checkpoint, Message
from mti_digest.models import MessageRecord


class FakeBatchSource:
    async def fetch_after(self, checkpoint: Checkpoint) -> Sequence[Message]:
        return ()


class FakeRealtimeSource(FakeBatchSource):
    async def listen(self) -> AsyncIterator[Message]:
        if False:
            yield MessageRecord(1, None, "", None, None, None, None)  # pragma: no cover


def test_batch_source_satisfies_message_source_without_realtime_listener() -> None:
    assert isinstance(FakeBatchSource(), MessageSource)
    assert not isinstance(FakeBatchSource(), RealtimeMessageSource)


def test_realtime_source_satisfies_both_source_capabilities() -> None:
    source = FakeRealtimeSource()

    assert isinstance(source, MessageSource)
    assert isinstance(source, RealtimeMessageSource)
