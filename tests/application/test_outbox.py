"""Outbox delivery durability: partial retry, recovery ordering, redelivery."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
from mbi.application.outbox import OutboxDispatcher
from mbi.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mbi.domain.incidents import DeliveryOutboxItem
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    BatchWindow,
    Checkpoint,
    Message,
    RenderedReport,
)
from mbi.errors import DeliveryError


class RecordingPublisher:
    """Granular sender fake; network calls are the events under test."""

    def __init__(self, events: list[str] | None = None) -> None:
        self.events = events if events is not None else []
        self.summary_calls = 0
        self.document_calls = 0
        self._next_id = 100

    def _issue(self) -> int:
        self._next_id += 1
        return self._next_id

    async def send_summary(self, _report: RenderedReport) -> int:
        self.events.append("send-summary")
        self.summary_calls += 1
        return self._issue()

    async def send_document(self, _report: RenderedReport, _path: Path) -> int:
        self.events.append("send-document")
        self.document_calls += 1
        return self._issue()


class FailingPublisher:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def send_summary(self, _report: RenderedReport) -> int:
        raise self._error

    async def send_document(self, _report: RenderedReport, _path: Path) -> int:
        raise self._error


class EventSource:
    def __init__(self, events: list[str], messages: tuple[Message, ...]) -> None:
        self._events = events
        self._messages = messages

    async def fetch_after(
        self, _checkpoint: Checkpoint, *, limit: int | None = None
    ) -> tuple[Message, ...]:
        self._events.append("fetch")
        return self._messages if limit is None else self._messages[:limit]

    async def latest_message_id(self) -> int:
        return self._messages[-1].id if self._messages else 0


class State:
    def __init__(self) -> None:
        self.checkpoint = Checkpoint(10)
        self.manifests: list = []

    def load(self) -> Checkpoint:
        return self.checkpoint

    def load_required(self) -> Checkpoint:
        return self.checkpoint

    def bootstrap(self, latest_id: int) -> Checkpoint:
        self.checkpoint = Checkpoint(latest_id)
        return self.checkpoint

    def commit(self, checkpoint: Checkpoint) -> Checkpoint:
        self.checkpoint = checkpoint
        return checkpoint

    def write_manifest(self, manifest) -> None:
        self.manifests.append(manifest)


class Analyzer:
    async def extract(self, chunk, _policy, _run_dir):
        return type(
            "Chunk",
            (),
            {
                "chunk_index": 0,
                "message_ids": tuple(item.id for item in chunk.messages),
                "content": "{}",
            },
        )()

    async def synthesize(self, _chunks, _policy, expected, _run_dir, *, source_links):
        assert expected == frozenset(source_links)
        return AnalysisResult((), "no findings", processed_message_ids=tuple(sorted(expected)))


class Renderer:
    def render(self, _analysis, context) -> RenderedReport:
        return RenderedReport("summary", "# report", "report.md", context.run_id)


class Reports:
    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, report: RenderedReport) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        return path


def _store(tmp_path: Path) -> SQLiteOperationalStore:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    return store


def _write_report(directory: Path, name: str, markdown: str = "# report") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(markdown, encoding="utf-8")
    return path


def _message(message_id: int) -> Message:
    return Message(message_id, datetime(2026, 7, 20, tzinfo=UTC), "x", None, None, None, None)


def _request(tmp_path: Path) -> RunDigestRequest:
    return RunDigestRequest(
        AnalysisPolicy("rules"),
        BatchWindow(10, 1000),
        datetime.now().astimezone().tzinfo,
        tmp_path / "reports",
        tmp_path / "run.lock",
        1,
    )


def _deps(
    tmp_path: Path,
    state: State,
    source: EventSource,
    publisher,
    outbox,
) -> RunDigestDependencies:
    return RunDigestDependencies(
        source,
        state,
        state,
        lambda _path: nullcontext(),
        Analyzer(),
        Renderer(),
        Reports(tmp_path / "reports"),
        publisher,
        lambda: datetime(2026, 7, 20, tzinfo=UTC),
        outbox=outbox,
    )


async def test_drain_sends_only_missing_document_after_summary_receipt(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    path = _write_report(tmp_path / "reports", "stale.md")
    store.outbox.enqueue(DeliveryOutboxItem("delivery-1", "run-1", path, "Stale summary"))
    store.outbox.record_summary("delivery-1", 101)
    publisher = RecordingPublisher()

    (item,) = await OutboxDispatcher(store.outbox, publisher).drain()

    assert publisher.summary_calls == 0
    assert publisher.document_calls == 1
    assert item.summary_message_id == 101
    assert item.document_message_id == 101
    assert item.status == "delivered"


async def test_run_drains_recovery_outbox_before_fetching_new_messages(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    store = _store(tmp_path)
    stale = _write_report(tmp_path / "reports", "stale.md")
    store.outbox.enqueue(DeliveryOutboxItem("delivery-stale", "run-stale", stale, "Stale"))
    state = State()
    deps = _deps(
        tmp_path,
        state,
        EventSource(events, (_message(41),)),
        RecordingPublisher(events),
        store.outbox,
    )

    outcome = await RunDigest().execute(_request(tmp_path), deps)

    assert outcome.status == "delivered"
    assert events.index("fetch") > events.index("send-summary")


async def test_drain_marks_failed_when_report_file_is_missing(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.outbox.enqueue(DeliveryOutboxItem("delivery-1", "run-1", tmp_path / "gone.md", "Summary"))

    with pytest.raises(DeliveryError, match="report file"):
        await OutboxDispatcher(store.outbox, RecordingPublisher()).drain()

    item = store.outbox.get("delivery-1")
    assert item is not None
    assert item.status == "failed"
    assert item.last_error is not None
    assert item.summary_message_id is None


async def test_drain_marks_ambiguous_and_reraises_on_transport_error(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    path = _write_report(tmp_path / "reports", "pending.md")
    store.outbox.enqueue(DeliveryOutboxItem("delivery-1", "run-1", path, "Summary"))
    publisher = FailingPublisher(DeliveryError("sendMessage failed due to transport error"))

    with pytest.raises(DeliveryError):
        await OutboxDispatcher(store.outbox, publisher).drain()

    item = store.outbox.get("delivery-1")
    assert item is not None
    assert item.status == "ambiguous"
    assert item.summary_message_id is None


async def test_drain_retries_ambiguous_delivery_on_next_drain(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    path = _write_report(tmp_path / "reports", "pending.md")
    store.outbox.enqueue(DeliveryOutboxItem("delivery-1", "run-1", path, "Summary"))
    with pytest.raises(DeliveryError):
        await OutboxDispatcher(
            store.outbox,
            FailingPublisher(DeliveryError("sendMessage failed due to transport error")),
        ).drain()
    assert store.outbox.get("delivery-1").status == "ambiguous"

    events: list[str] = []
    await OutboxDispatcher(store.outbox, RecordingPublisher(events)).drain()

    item = store.outbox.get("delivery-1")
    assert item is not None
    assert item.status == "delivered"
    assert item.summary_message_id is not None
    assert item.document_message_id is not None
    assert events == ["send-summary", "send-document"]


async def test_terminal_outbox_item_does_not_block_redelivery(tmp_path: Path) -> None:
    store = _store(tmp_path)
    state = State()
    failing = _deps(
        tmp_path,
        state,
        EventSource([], (_message(41),)),
        FailingPublisher(DeliveryError("sendMessage failed due to transport error")),
        store.outbox,
    )
    with pytest.raises(DeliveryError):
        await RunDigest().execute(_request(tmp_path), failing)

    working = _deps(
        tmp_path,
        state,
        EventSource([], (_message(41),)),
        RecordingPublisher(),
        store.outbox,
    )
    outcome = await RunDigest().execute(_request(tmp_path), working)

    assert outcome.status == "delivered"
    assert state.checkpoint.last_processed_message_id == 41


async def test_drain_marks_failed_on_client_error_without_retry(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    path = _write_report(tmp_path / "reports", "pending.md")
    store.outbox.enqueue(DeliveryOutboxItem("delivery-1", "run-1", path, "Summary"))
    publisher = FailingPublisher(DeliveryError("sendMessage failed: HTTP 404 Not Found"))

    with pytest.raises(DeliveryError):
        await OutboxDispatcher(store.outbox, publisher).drain()

    item = store.outbox.get("delivery-1")
    assert item is not None
    assert item.status == "failed"
    assert item.summary_message_id is None


@pytest.mark.parametrize(
    ("detail", "expected_status"),
    [
        ("sendMessage failed: HTTP 422 Unprocessable Entity", "failed"),
        ("sendMessage failed: HTTP 429 Too Many Requests", "ambiguous"),
    ],
)
async def test_drain_client_error_classification(
    tmp_path: Path, detail: str, expected_status: str
) -> None:
    store = _store(tmp_path)
    path = _write_report(tmp_path / "reports", "pending.md")
    store.outbox.enqueue(DeliveryOutboxItem("delivery-1", "run-1", path, "Summary"))
    publisher = FailingPublisher(DeliveryError(detail))

    with pytest.raises(DeliveryError):
        await OutboxDispatcher(store.outbox, publisher).drain()

    item = store.outbox.get("delivery-1")
    assert item is not None
    assert item.status == expected_status


async def test_drain_pages_through_more_items_than_one_batch(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    path = _write_report(tmp_path / "reports", "pending.md")
    for index in range(51):
        store.outbox.enqueue(
            DeliveryOutboxItem(f"delivery-{index}", f"run-{index}", path, "Summary")
        )
    publisher = RecordingPublisher()

    drained = await OutboxDispatcher(store.outbox, publisher).drain()

    assert len(drained) == 51
    assert publisher.summary_calls == 51
    assert publisher.document_calls == 51
    assert store.outbox.pending() == ()


async def test_outbox_run_delivers_and_commits_checkpoint(tmp_path: Path) -> None:
    store = _store(tmp_path)
    state = State()
    deps = _deps(
        tmp_path,
        state,
        EventSource([], (_message(41),)),
        RecordingPublisher(),
        store.outbox,
    )

    outcome = await RunDigest().execute(_request(tmp_path), deps)

    assert outcome.status == "delivered"
    assert state.checkpoint.last_processed_message_id == 41
    assert [item.status for item in state.manifests][-2:] == ["delivered", "committed"]
    pending = store.outbox.pending()
    assert pending == ()
