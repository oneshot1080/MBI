from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mti_digest.application.stages import canonical_message_json, chunk_messages
from mti_digest.domain.models import Message


def message(message_id: int, text: str = "message") -> Message:
    return Message(
        id=message_id,
        timestamp=datetime(2026, 7, 20, tzinfo=UTC),
        text=text,
        url=f"https://t.me/example/{message_id}",
        media_type=None,
        reply_to_id=None,
        forwarded_from=None,
    )


def test_chunking_accounts_for_every_id_once():
    messages = tuple(message(index, text="x" * 40) for index in range(1, 76))

    chunks = chunk_messages(messages, max_messages=30, max_characters=1000)

    ids = [record.id for chunk in chunks for record in chunk.messages]
    assert ids == list(range(1, 76))
    assert len(ids) == len(set(ids))
    assert all(len(chunk.messages) <= 30 for chunk in chunks)


def test_chunking_keeps_oversized_message_intact_in_its_own_chunk():
    oversized = message(2, text="\u00e1" * 1_000)

    chunks = chunk_messages((message(1), oversized, message(3)), 2, 100)

    assert [tuple(record.id for record in chunk.messages) for chunk in chunks] == [
        (1,),
        (2,),
        (3,),
    ]
    assert chunks[1].messages[0] == oversized


def test_chunking_budgets_full_serialized_metadata_not_just_text():
    first = message(1, text="x")
    second = Message(
        id=2,
        timestamp=first.timestamp,
        text="x",
        url=first.url,
        media_type="document",
        reply_to_id=1,
        forwarded_from="source-with-a-long-metadata-name" * 5,
    )
    budget = (
        len(canonical_message_json(first).encode("utf-8"))
        + len(canonical_message_json(second).encode("utf-8"))
        - 1
    )

    chunks = chunk_messages((first, second), max_messages=10, max_characters=budget)

    assert [tuple(record.id for record in chunk.messages) for chunk in chunks] == [(1,), (2,)]


@pytest.mark.parametrize("max_messages,max_characters", [(0, 100), (1, 0)])
def test_chunking_rejects_non_positive_limits(max_messages: int, max_characters: int):
    with pytest.raises(ValueError, match="must be positive"):
        chunk_messages((message(1),), max_messages, max_characters)
