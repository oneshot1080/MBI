"""Reliable, at-least-once orchestration for scheduled MTI digest runs."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from .chunking import chunk_messages
from .errors import DigestError
from .models import AppConfig, MessageRecord, RunManifest, SynthesisResult
from .report import ReportContext, RenderedReport, render_report
from .state import PipelineState, RunLock, StateStore


RUN_STATUSES = frozenset({
    "started", "no_new_messages", "analyzed", "rendered", "summary_sent",
    "delivered", "committed", "delivered_uncommitted", "failed", "dry_run",
})


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """The terminal state of one scheduled digest execution."""

    status: str
    run_id: str
    report_path: Path | None = None
    checkpoint: int | None = None


class DigestPipeline:
    """Fetch, analyze, deliver, then commit a checkpoint exactly in that order."""

    def __init__(
        self,
        config: AppConfig,
        source: Any,
        state: StateStore,
        codex: Any,
        publisher: Any,
        *,
        report_dir: Path,
        report_renderer: Callable[[SynthesisResult, ReportContext], RenderedReport] = render_report,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        lock_factory: Callable[[Path], AbstractContextManager[object]] = RunLock,
        pipeline_version: str = "0.1.0",
    ) -> None:
        self.config = config
        self.source = source
        self.state = state
        self.codex = codex
        self.publisher = publisher
        self.report_dir = report_dir
        self.report_renderer = report_renderer
        self.clock = clock
        self.lock_factory = lock_factory
        self.pipeline_version = pipeline_version

    async def bootstrap(self) -> PipelineState:
        """Record the current newest ID, deliberately skipping historical backlog."""
        with self.lock_factory(self.state.state_dir / "run.lock"):
            existing = self.state.load()
            if existing is not None:
                return existing
            latest_id = await self.source.latest_message_id()
            return self.state.bootstrap(latest_id)

    async def run(self, dry_run: bool = False) -> RunOutcome:
        """Run one full digest cycle without advancing state before confirmed delivery."""
        with self.lock_factory(self.state.state_dir / "run.lock"):
            started_at = _aware(self.clock())
            run_id = _run_id(started_at)
            messages: tuple[MessageRecord, ...] = ()
            delivered_uncommitted = False
            manifest = self._manifest(run_id, started_at, 0, "started")
            self.state.write_manifest(manifest)
            try:
                checkpoint = self.state.load_required().last_processed_message_id
                messages = await self.source.fetch_after(checkpoint)
                if not messages:
                    self._write_status(run_id, started_at, 0, "no_new_messages")
                    return RunOutcome("no_new_messages", run_id, checkpoint=checkpoint)

                run_dir = self.report_dir / ".runs" / run_id
                projection = self._rules_projection()
                chunks = chunk_messages(
                    messages, self.config.batch.messages_per_batch, self.config.batch.max_characters
                )
                extracted = [
                    await self.codex.extract(chunk, projection, run_dir)
                    for chunk in chunks
                ]
                expected_ids = {message.id for message in messages}
                synthesis = await self.codex.synthesize(
                    extracted, projection, expected_ids, run_dir,
                    source_links={message.id: message.url for message in messages},
                )
                self._write_status(run_id, started_at, len(messages), "analyzed")

                report = self.report_renderer(synthesis, ReportContext(
                    processed_ids=tuple(message.id for message in messages),
                    excluded_ids=(),
                    local_time=started_at,
                    timezone=self.config.timezone,
                    rules_hash=self.config.rules_hash,
                    pipeline_version=self.pipeline_version,
                    run_id=run_id,
                    priority_ranks=self.config.priorities,
                ))
                report_path = self._write_report(report)
                self._write_status(run_id, started_at, len(messages), "rendered")
                if dry_run:
                    self._write_status(run_id, started_at, len(messages), "dry_run")
                    return RunOutcome("dry_run", run_id, report_path, max(expected_ids))

                await self.publisher.publish(report, report_path)
                self._write_status(run_id, started_at, len(messages), "delivered")
                try:
                    self.state.commit(max(expected_ids))
                except Exception:
                    delivered_uncommitted = True
                    self._write_status(run_id, started_at, len(messages), "delivered_uncommitted")
                    raise
                self._write_status(run_id, started_at, len(messages), "committed")
                self._cleanup_old_reports(started_at)
                return RunOutcome("delivered", run_id, report_path, max(expected_ids))
            except Exception as error:
                if not delivered_uncommitted:
                    self._write_failed_safely(run_id, started_at, len(messages))
                if isinstance(error, DigestError):
                    raise
                raise DigestError("digest pipeline failed") from error

    def _manifest(self, run_id: str, started_at: datetime, count: int, status: str) -> RunManifest:
        if status not in RUN_STATUSES:
            raise ValueError(f"unsupported run status: {status}")
        return RunManifest(run_id, started_at, _aware(self.clock()), self.config.rules_hash, count, status)

    def _write_status(self, run_id: str, started_at: datetime, count: int, status: str) -> None:
        self.state.write_manifest(self._manifest(run_id, started_at, count, status))

    def _write_failed_safely(self, run_id: str, started_at: datetime, count: int) -> None:
        try:
            self._write_status(run_id, started_at, count, "failed")
        except Exception:
            pass

    def _write_report(self, report: RenderedReport) -> Path:
        self.report_dir.mkdir(parents=True, exist_ok=True)
        path = self.report_dir / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        return path

    def _cleanup_old_reports(self, now: datetime) -> None:
        cutoff = _aware(now) - timedelta(days=self.config.report.retention_days)
        if not self.report_dir.exists():
            return
        for path in self.report_dir.glob("*.md"):
            try:
                if datetime.fromtimestamp(path.stat().st_mtime, tz=UTC) < cutoff:
                    path.unlink()
            except OSError:
                continue

    def _rules_projection(self) -> Mapping[str, object]:
        return {
            "rules_hash": self.config.rules_hash,
            "rules": [
                {
                    "id": rule.id,
                    "priority": rule.priority,
                    "description": rule.description,
                    "criteria": dict(rule.criteria),
                }
                for rule in self.config.rules if rule.enabled
            ],
            "catalogs": dict(self.config.catalogs),
            "priorities": dict(self.config.priorities),
            "evidence_policy": dict(self.config.evidence_policy),
        }


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise DigestError("clock returned a naive datetime")
    return value.astimezone(UTC)


def _run_id(now: datetime) -> str:
    return f"{now:%Y%m%dT%H%M%SZ}-{uuid4().hex}"
