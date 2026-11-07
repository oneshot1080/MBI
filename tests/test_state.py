from __future__ import annotations

import os
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from filelock import FileLock

from mbi.adapters.state import (
    FilesystemCheckpointRepository,
    FilesystemRunLock,
    FilesystemRunManifestRepository,
    StateDurabilityError,
)
from mbi.domain.models import Checkpoint, RunManifest, RunTelemetry
from mbi.errors import StateError


def test_bootstrap_is_create_only_and_reads_production_state(tmp_path):
    repository = FilesystemCheckpointRepository(tmp_path)

    checkpoint = repository.bootstrap(900)

    assert checkpoint == Checkpoint(900)
    assert repository.load_required() == Checkpoint(900)
    with pytest.raises(StateError, match="already initialized"):
        repository.bootstrap(901)


def test_bootstrap_rejects_another_initializer(tmp_path):
    repository = FilesystemCheckpointRepository(tmp_path)

    with FileLock(tmp_path / ".bootstrap.lock", timeout=0):
        with pytest.raises(StateError, match="bootstrap already in progress"):
            repository.bootstrap(900)


def test_commit_is_monotonic(tmp_path):
    repository = FilesystemCheckpointRepository(tmp_path)
    repository.bootstrap(10)

    with pytest.raises(StateError, match="cannot move backwards"):
        repository.commit(Checkpoint(9))
    assert repository.load_required() == Checkpoint(10)


def test_commit_preserves_previous_checkpoint_when_replace_fails(tmp_path, monkeypatch):
    repository = FilesystemCheckpointRepository(tmp_path)
    repository.bootstrap(10)
    monkeypatch.setattr(os, "replace", Mock(side_effect=OSError("disk failure")))

    with pytest.raises(StateError, match="atomic state commit failed"):
        repository.commit(Checkpoint(11))

    assert repository.load_required() == Checkpoint(10)


def test_commit_reports_durability_uncertainty_after_replace(tmp_path, monkeypatch):
    repository = FilesystemCheckpointRepository(tmp_path)
    repository.bootstrap(10)
    monkeypatch.setattr(
        "mbi.adapters.state._atomic.fsync_parent",
        Mock(side_effect=OSError("directory sync failure")),
    )

    with pytest.raises(StateDurabilityError) as raised:
        repository.commit(Checkpoint(11))

    assert raised.value.checkpoint_may_have_advanced is True
    assert repository.load_required() == Checkpoint(11)


def test_manifest_repository_round_trips_existing_production_format(tmp_path):
    repository = FilesystemRunManifestRepository(tmp_path)
    manifest = RunManifest(
        run_id="2026-07-20T01-02-03Z",
        started_at=datetime(2026, 7, 20, 1, 2, 3, tzinfo=UTC),
        completed_at=datetime(2026, 7, 20, 1, 3, 4, tzinfo=UTC),
        rules_hash="abc123",
        message_count=4,
        status="delivered_uncommitted",
        message_id_min=10,
        message_id_max=13,
        chunk_count=2,
        artifact_id="digest.md",
        delivery_state="delivered",
        summary_message_id=101,
        document_message_id=102,
        error_category="state",
        telemetry=RunTelemetry(
            codex_invocations=2,
            analysis_attempts=3,
            prompt_bytes=1200,
            input_bytes=3400,
            rules_bytes=5600,
            schema_bytes=7800,
            bytes_out=900,
            duration_ms=4500,
        ),
    )

    repository.write_manifest(manifest)

    assert repository.load(manifest.run_id) == manifest


def test_manifest_repository_rejects_path_traversal(tmp_path):
    repository = FilesystemRunManifestRepository(tmp_path)
    manifest = RunManifest("../escape", datetime.now(UTC), None, "rules", 0)

    with pytest.raises(StateError, match="invalid manifest run id"):
        repository.write_manifest(manifest)


def test_run_lock_rejects_concurrent_runs(tmp_path):
    with FilesystemRunLock(tmp_path / "run.lock"):
        with pytest.raises(StateError, match="already running"):
            with FilesystemRunLock(tmp_path / "run.lock"):
                pass
