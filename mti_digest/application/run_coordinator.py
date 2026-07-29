"""Lifecycle coordination around the delivery-first application use case."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Callable, Sequence

from mti_digest.application.process_messages import ProcessMessagesUseCase
from mti_digest.application.run_ports import (
    RunCheckpointStore,
    RunLockFactory,
    RunManifestStore,
    RunMessageSource,
)
from mti_digest.domain.models import Checkpoint, Message, RunManifest
from mti_digest.errors import DigestError


@dataclass(frozen=True, slots=True)
class CoordinatedRun:
    status: str
    run_id: str
    checkpoint: int
    report_path: Path | None = None


@dataclass(slots=True)
class RunLifecycle:
    run_id: str
    started_at: datetime
    messages: tuple[Message, ...] = ()
    status: str = "started"
    delivery_state: str = "none"
    artifact_id: str | None = None
    summary_message_id: int | None = None
    document_message_id: int | None = None
    error_category: str | None = None
    error_detail: str | None = None


class DigestRunCoordinator:
    """Own run lock, manifest lifecycle and recovery-visible failure state."""

    def __init__(
        self,
        source: RunMessageSource,
        checkpoint_store: RunCheckpointStore,
        manifest_store: RunManifestStore,
        processor: ProcessMessagesUseCase,
        *,
        lock_factory: RunLockFactory,
        lock_path: Path,
        rules_hash: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.source = source
        self.checkpoint_store = checkpoint_store
        self.manifest_store = manifest_store
        self.processor = processor
        self.lock_factory = lock_factory
        self.lock_path = lock_path
        self.rules_hash = rules_hash
        self.clock = clock

    async def run(self, *, dry_run: bool = False) -> CoordinatedRun:
        with self.lock_factory(self.lock_path):
            checkpoint = self.checkpoint_store.load_required()
            lifecycle = RunLifecycle(
                self._pending_run_id(checkpoint.last_processed_message_id),
                self._aware(self.clock()),
            )
            self._record(lifecycle)
            try:
                messages = tuple(await self.source.fetch_after(checkpoint))
                if not messages:
                    lifecycle.status = "no_new_messages"
                    self._record(lifecycle)
                    return CoordinatedRun(
                        "no_new_messages", lifecycle.run_id, checkpoint.last_processed_message_id
                    )
                lifecycle.run_id = self._run_id(messages)
                lifecycle.messages = messages
                self._record(lifecycle)
                self.processor.on_delivered = lambda: setattr(
                    lifecycle, "delivery_state", "delivered"
                )
                outcome = await self.processor.execute(messages, dry_run=dry_run)
                if dry_run:
                    lifecycle.status = "dry_run"
                    self._record(lifecycle)
                    return CoordinatedRun(
                        "dry_run",
                        lifecycle.run_id,
                        checkpoint.last_processed_message_id,
                        outcome.report_path,
                    )
                lifecycle.status = "committed"
                self._record(lifecycle)
                return CoordinatedRun(
                    "delivered", lifecycle.run_id, outcome.checkpoint, outcome.report_path
                )
            except Exception as error:
                lifecycle.error_detail = str(error)
                lifecycle.error_category = type(error).__name__
                lifecycle.status = (
                    "delivered_uncommitted" if lifecycle.delivery_state == "delivered" else "failed"
                )
                self._record_safely(lifecycle)
                if isinstance(error, DigestError):
                    raise
                raise

    def _record(self, lifecycle: RunLifecycle) -> None:
        ids = tuple(message.id for message in lifecycle.messages)
        self.manifest_store.write_manifest(
            RunManifest(
                run_id=lifecycle.run_id,
                started_at=lifecycle.started_at,
                completed_at=self._aware(self.clock()),
                rules_hash=self.rules_hash,
                message_count=len(ids),
                status=lifecycle.status,
                message_id_min=min(ids) if ids else None,
                message_id_max=max(ids) if ids else None,
                delivery_state=lifecycle.delivery_state,
                artifact_id=lifecycle.artifact_id,
                summary_message_id=lifecycle.summary_message_id,
                document_message_id=lifecycle.document_message_id,
                error_category=lifecycle.error_category,
                error_detail=lifecycle.error_detail,
            )
        )

    def _record_safely(self, lifecycle: RunLifecycle) -> None:
        try:
            self._record(lifecycle)
        except Exception:
            pass

    def _run_id(self, messages: Sequence[Message]) -> str:
        payload = "\n".join([self.rules_hash, *(str(message.id) for message in messages)])
        return f"mti-{sha256(payload.encode()).hexdigest()[:24]}"

    def _pending_run_id(self, checkpoint: int) -> str:
        payload = f"{checkpoint}\n{self.rules_hash}"
        return f"mti-pending-{sha256(payload.encode()).hexdigest()[:24]}"

    @staticmethod
    def _aware(value: datetime) -> datetime:
        if value.tzinfo is None:
            raise DigestError("clock returned a naive datetime")
        return value.astimezone(UTC)
