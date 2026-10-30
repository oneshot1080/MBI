from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from mbi.application.ports import MessageSource, RealtimeMessageSource
from mbi.domain.models import Checkpoint, Message


class FakeBatchSource:
    async def fetch_after(
        self, checkpoint: Checkpoint, *, limit: int | None = None
    ) -> Sequence[Message]:
        return ()

    async def latest_message_id(self) -> int:
        return 0


class FakeRealtimeSource(FakeBatchSource):
    async def listen(self, checkpoint: Checkpoint) -> AsyncIterator[Message]:
        if False:
            yield Message(1, None, "", None, None, None, None)  # pragma: no cover


def test_batch_source_satisfies_message_source_without_realtime_listener() -> None:
    assert isinstance(FakeBatchSource(), MessageSource)
    assert not isinstance(FakeBatchSource(), RealtimeMessageSource)


def test_realtime_source_satisfies_both_source_capabilities() -> None:
    source = FakeRealtimeSource()

    assert isinstance(source, MessageSource)
    assert isinstance(source, RealtimeMessageSource)
