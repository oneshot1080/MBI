"""Reliable, at-least-once orchestration for scheduled MTI digest runs."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from shutil import rmtree
from typing import Any

from .application.process_messages import ProcessMessagesUseCase
from .chunking import canonical_message_json, chunk_messages
from .errors import (
    AnalysisError, DeliveryError, DigestError, SourceError, StateError,
    ValidationError,
)
from .models import AppConfig, MessageRecord, RunManifest, SynthesisResult
from .report import ReportContext, RenderedReport, render_report
from .state import PipelineState, RunLock, StateStore


RUN_STATUSES = frozenset({
    "started", "no_new_messages", "analyzed", "rendered", "summary_sent",
    "delivered", "committed", "delivered_uncommitted", "failed", "dry_run",
})


@dataclass(frozen=True, slots=True)
class RunOutcome:
    status: str
    run_id: str
    report_path: Path | None = None
    checkpoint: int | None = None


@dataclass(slots=True)
class _Lifecycle:
    run_id: str
    started_at: datetime
    messages: tuple[MessageRecord, ...]
    chunk_count: int = 0
    artifact_id: str | None = None
    delivery_state: str = "none"
    summary_message_id: int | None = None
    document_message_id: int | None = None
    error_category: str | None = None
    error_detail: str | None = None


class DigestPipeline:
    """Fetch, analyze, deliver, then commit a checkpoint exactly in that order."""

    def __init__(
        self, config: AppConfig, source: Any, state: StateStore, codex: Any,
        publisher: Any, *, report_dir: Path,
        report_renderer: Callable[[SynthesisResult, ReportContext], RenderedReport] = render_report,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        lock_factory: Callable[[Path], AbstractContextManager[object]] = RunLock,
        pipeline_version: str = "0.1.0",
    ) -> None:
        self.config, self.source, self.state = config, source, state
        self.codex, self.publisher = codex, publisher
        self.report_dir, self.report_renderer = report_dir, report_renderer
        self.clock, self.lock_factory, self.pipeline_version = clock, lock_factory, pipeline_version

    async def bootstrap(self) -> PipelineState:
        """Record the newest source ID once, deliberately skipping all backlog."""
        with self.lock_factory(self.state.state_dir / "run.lock"):
            existing = self.state.load()
            if existing is not None:
                return existing
            return self.state.bootstrap(await self.source.latest_message_id())

    async def run(self, dry_run: bool = False) -> RunOutcome:
        """Execute one digest with recoverable artifacts and no early checkpoint commit."""
        with self.lock_factory(self.state.state_dir / "run.lock"):
            started_at = _aware(self.clock())
            lifecycle: _Lifecycle | None = None
            checkpoint_committed = False
            try:
                checkpoint = self.state.load_required().last_processed_message_id
                lifecycle = _Lifecycle(_pending_run_id(checkpoint, self.config.rules_hash), started_at, ())
                self._record(lifecycle, "started")
                messages = await self.source.fetch_after(checkpoint)
                if not messages:
                    self._record(lifecycle, "no_new_messages")
                    return RunOutcome("no_new_messages", lifecycle.run_id, checkpoint=checkpoint)
                lifecycle = _Lifecycle(_run_id(messages, self.config.rules_hash), started_at, messages)
                self._record(lifecycle, "started")

                if dry_run:
                    synthesis = await self._analyze(messages, lifecycle)
                    report = self._render(synthesis, messages, lifecycle, started_at)
                    report_path = self._write_report(report)
                    lifecycle.artifact_id = report_path.name
                    self._record(lifecycle, "rendered")
                    self._record(lifecycle, "dry_run")
                    return RunOutcome("dry_run", lifecycle.run_id, report_path, max(message.id for message in messages))

                processor = ProcessMessagesUseCase(
                    lambda batch: self._analyze(batch, lifecycle),
                    lambda synthesis, batch: self._render(synthesis, batch, lifecycle, started_at),
                    lambda report: self._write_and_record(report, lifecycle),
                    lambda report, report_path: self._publish_and_record(report, report_path, lifecycle),
                    lambda message_id: self.state.commit(message_id),
                )
                outcome = await processor.execute(messages)
                checkpoint_committed = True
                self._record(lifecycle, "committed")
                self._cleanup_old_artifacts(started_at)
                return RunOutcome("delivered", lifecycle.run_id, outcome.report_path, outcome.checkpoint)
            except Exception as error:
                if lifecycle is not None:
                    lifecycle.error_category = _error_category(error)
                    lifecycle.error_detail = _safe_error_detail(error)
                    if checkpoint_committed:
                        self._record_safely(lifecycle, "committed")
                    elif lifecycle.delivery_state == "delivered":
                        self._record_safely(lifecycle, "delivered_uncommitted")
                    elif lifecycle.delivery_state == "summary_sent":
                        self._record_safely(lifecycle, "summary_sent")
                    else:
                        self._record_safely(lifecycle, "failed")
                if isinstance(error, DigestError):
                    raise
                raise DigestError(f"digest pipeline failed ({_safe_error_detail(error)})") from error

    def _record(self, lifecycle: _Lifecycle, status: str) -> None:
        if status not in RUN_STATUSES:
            raise ValueError(f"unsupported run status: {status}")
        ids = tuple(message.id for message in lifecycle.messages)
        self.state.write_manifest(RunManifest(
            run_id=lifecycle.run_id, started_at=lifecycle.started_at,
            completed_at=_aware(self.clock()), rules_hash=self.config.rules_hash,
            message_count=len(ids), status=status,
            message_id_min=min(ids) if ids else None, message_id_max=max(ids) if ids else None,
            chunk_count=lifecycle.chunk_count, artifact_id=lifecycle.artifact_id,
            delivery_state=lifecycle.delivery_state,
            summary_message_id=lifecycle.summary_message_id,
            document_message_id=lifecycle.document_message_id,
            error_category=lifecycle.error_category,
            error_detail=lifecycle.error_detail,
        ))

    def _record_safely(self, lifecycle: _Lifecycle, status: str) -> None:
        try:
            self._record(lifecycle, status)
        except Exception:
            pass

    async def _analyze(
        self, messages: tuple[MessageRecord, ...], lifecycle: _Lifecycle
    ) -> SynthesisResult:
        run_dir = self.report_dir / ".runs" / lifecycle.run_id
        chunks = chunk_messages(
            messages, self.config.batch.messages_per_batch, self.config.batch.max_characters
        )
        lifecycle.chunk_count = len(chunks)
        projection = self._rules_projection()
        extracted = [
            await self.codex.extract(chunk, projection, run_dir / f"extract-{index:04d}")
            for index, chunk in enumerate(chunks)
        ]
        expected_ids = {message.id for message in messages}
        synthesis = await self.codex.synthesize(
            extracted, projection, expected_ids, run_dir / "synthesize",
            source_links={message.id: message.url for message in messages},
        )
        self._record(lifecycle, "analyzed")
        return synthesis

    def _render(
        self, synthesis: SynthesisResult, messages: tuple[MessageRecord, ...],
        lifecycle: _Lifecycle, started_at: datetime,
    ) -> RenderedReport:
        return self.report_renderer(synthesis, ReportContext(
            processed_ids=synthesis.processed_message_ids or tuple(message.id for message in messages),
            excluded_ids=synthesis.excluded_message_ids,
            local_time=started_at, timezone=self.config.timezone,
            rules_hash=self.config.rules_hash, pipeline_version=self.pipeline_version,
            run_id=lifecycle.run_id, priority_ranks=self.config.priorities,
            read_ids=tuple(message.id for message in messages),
        ))

    def _write_and_record(self, report: RenderedReport, lifecycle: _Lifecycle) -> Path:
        report_path = self._write_report(report)
        lifecycle.artifact_id = report_path.name
        self._record(lifecycle, "rendered")
        return report_path

    async def _publish_and_record(
        self, report: RenderedReport, report_path: Path, lifecycle: _Lifecycle
    ) -> tuple[int, int]:
        lifecycle.summary_message_id = await self.publisher.send_summary(report)
        lifecycle.delivery_state = "summary_sent"
        self._record(lifecycle, "summary_sent")
        lifecycle.document_message_id = await self.publisher.send_document(report, report_path)
        lifecycle.delivery_state = "delivered"
        self._record(lifecycle, "delivered")
        return lifecycle.summary_message_id, lifecycle.document_message_id

    def _write_report(self, report: RenderedReport) -> Path:
        self.report_dir.mkdir(parents=True, exist_ok=True)
        path = self.report_dir / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        return path

    def _cleanup_old_artifacts(self, now: datetime) -> None:
        cutoff = _aware(now) - timedelta(days=self.config.report.retention_days)
        if not self.report_dir.exists():
            return
        for path in self.report_dir.glob("*.md"):
            self._remove_if_expired(path, cutoff, is_directory=False)
        runs_dir = self.report_dir / ".runs"
        if runs_dir.exists():
            for path in runs_dir.iterdir():
                if path.is_dir() and path.parent == runs_dir:
                    self._remove_if_expired(path, cutoff, is_directory=True)

    @staticmethod
    def _remove_if_expired(path: Path, cutoff: datetime, *, is_directory: bool) -> None:
        try:
            if datetime.fromtimestamp(path.stat().st_mtime, tz=UTC) >= cutoff:
                return
            if is_directory:
                rmtree(path)
            else:
                path.unlink()
        except OSError:
            return

    def _rules_projection(self) -> Mapping[str, object]:
        return {
            "rules_hash": self.config.rules_hash,
            "rules": [{"id": rule.id, "priority": rule.priority, "description": rule.description, "criteria": dict(rule.criteria)} for rule in self.config.rules if rule.enabled],
            "catalogs": dict(self.config.catalogs), "priorities": dict(self.config.priorities),
            "evidence_policy": dict(self.config.evidence_policy),
        }


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise DigestError("clock returned a naive datetime")
    return value.astimezone(UTC)


def _run_id(messages: tuple[MessageRecord, ...], rules_hash: str) -> str:
    payload = "\n".join([rules_hash, *(canonical_message_json(message) for message in messages)])
    return f"mti-{sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def _pending_run_id(checkpoint: int, rules_hash: str) -> str:
    payload = f"{checkpoint}\n{rules_hash}"
    return f"mti-pending-{sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def _error_category(error: Exception) -> str:
    if isinstance(error, SourceError):
        return "source"
    if isinstance(error, AnalysisError):
        return "codex"
    if isinstance(error, ValidationError):
        return "validation"
    if isinstance(error, DeliveryError):
        return "delivery"
    if isinstance(error, StateError):
        return "state"
    return "internal"


def _safe_error_detail(error: Exception) -> str:
    """Expose only the exception class, never a potentially sensitive message."""
    return type(error).__name__
