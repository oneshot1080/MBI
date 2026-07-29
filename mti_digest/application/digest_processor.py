"""Application-facing digest processor assembled from provider-neutral ports."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, Protocol, cast
from zoneinfo import ZoneInfo

from mti_digest.application.process_messages import ProcessMessagesUseCase, ProcessOutcome
from mti_digest.domain.models import DeliveryReceipt, Message, RenderedReport
from mti_digest.chunking import chunk_messages
from mti_digest.report import ReportContext


class BatchPolicy(Protocol):
    @property
    def messages_per_batch(self) -> int: ...

    @property
    def max_characters(self) -> int: ...


class RulePolicy(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def enabled(self) -> bool: ...

    @property
    def priority(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def criteria(self) -> Mapping[str, object]: ...


class DigestConfiguration(Protocol):
    @property
    def timezone(self) -> ZoneInfo: ...

    @property
    def batch(self) -> BatchPolicy: ...

    @property
    def rules(self) -> Sequence[RulePolicy]: ...

    @property
    def rules_hash(self) -> str: ...

    @property
    def catalogs(self) -> Mapping[str, object]: ...

    @property
    def priorities(self) -> Mapping[str, int]: ...

    @property
    def evidence_policy(self) -> Mapping[str, object]: ...


class DigestProcessor:
    """Adapt configured analysis/render/delivery ports to one application run."""

    def __init__(
        self,
        config: DigestConfiguration,
        analyzer: Any,
        renderer: Any,
        report_store: Any,
        publisher: Any,
        checkpoint_store: Any,
        report_dir: Path,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.config = config
        self.analyzer = analyzer
        self.renderer = renderer
        self.report_store = report_store
        self.publisher = publisher
        self.checkpoint_store = checkpoint_store
        self.report_dir = report_dir
        self.clock = clock
        self.on_delivered: Callable[[], None] | None = None
        self._messages: tuple[Message, ...] = ()
        self._run_id = ""

    async def execute(
        self, messages: Sequence[Message], *, dry_run: bool = False
    ) -> ProcessOutcome:
        self._messages = tuple(sorted(messages, key=lambda item: item.id))
        self._run_id = self._make_run_id(self._messages)
        if dry_run:
            analysis = await self._analyze(self._messages)
            report = self._render(analysis, self._messages)
            report_path = self.report_store.write(report)
            return ProcessOutcome(
                report, report_path, DeliveryReceipt(external_id="dry-run"), self._messages[-1].id
            )
        processor = ProcessMessagesUseCase(
            analyze=self._analyze,
            render=self._render,
            write_report=self.report_store.write,
            publish=self.publisher.publish,
            commit_checkpoint=self.checkpoint_store.commit,
            on_delivered=self._notify_delivered,
        )
        return await processor.execute(self._messages)

    async def _analyze(self, messages: Sequence[Message]) -> object:
        run_dir = self.report_dir / ".runs" / self._run_id
        projection = self._rules_projection()
        chunks = chunk_messages(
            messages, self.config.batch.messages_per_batch, self.config.batch.max_characters
        )
        extracted: list[object] = []
        for index, chunk in enumerate(chunks):
            extracted.append(
                await self.analyzer.extract(chunk, projection, run_dir / f"extract-{index:04d}")
            )
        return await self.analyzer.synthesize(
            extracted,
            projection,
            {message.id for message in messages},
            run_dir / "synthesize",
            source_links={message.id: message.url for message in messages},
        )

    def _render(self, analysis: object, messages: Sequence[Message]) -> RenderedReport:
        return cast(
            RenderedReport,
            self.renderer.render(
                analysis,
                ReportContext(
                    processed_ids=tuple(message.id for message in messages),
                    excluded_ids=tuple(getattr(analysis, "excluded_message_ids", ())),
                    local_time=self.clock(),
                    timezone=self.config.timezone,
                    rules_hash=self.config.rules_hash,
                    pipeline_version="0.1.0",
                    run_id=self._run_id,
                    priority_ranks=self.config.priorities,
                    read_ids=tuple(message.id for message in messages),
                ),
            ),
        )

    def _notify_delivered(self) -> None:
        if self.on_delivered is not None:
            self.on_delivered()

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
                for rule in self.config.rules
                if rule.enabled
            ],
            "catalogs": dict(self.config.catalogs),
            "priorities": dict(self.config.priorities),
            "evidence_policy": dict(self.config.evidence_policy),
        }

    def _make_run_id(self, messages: Sequence[Message]) -> str:
        payload = "\n".join([self.config.rules_hash, *(str(message.id) for message in messages)])
        return f"mti-{sha256(payload.encode()).hexdigest()[:24]}"
