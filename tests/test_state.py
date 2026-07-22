from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from filelock import FileLock

from mti_digest.errors import StateError
from mti_digest.models import RunManifest
from mti_digest import state as state_module
from mti_digest.state import RunLock, StateDurabilityError, StateStore


def test_bootstrap_is_create_only(tmp_path):
    store = StateStore(tmp_path)

    state = store.bootstrap(900)

    assert state.last_processed_message_id == 900
    assert state.updated_at.tzinfo is UTC
    with pytest.raises(StateError, match="already initialized"):
        store.bootstrap(901)


def test_bootstrap_rejects_when_another_initializer_holds_the_lock(tmp_path):
    store = StateStore(tmp_path)

    with FileLock(tmp_path / ".bootstrap.lock", timeout=0):
        with pytest.raises(StateError, match="bootstrap already in progress"):
            store.bootstrap(900)

    assert store.load() is None


def test_commit_keeps_previous_state_when_replace_fails(tmp_path, monkeypatch):
    store = StateStore(tmp_path)
    store.bootstrap(10)
    monkeypatch.setattr(os, "replace", Mock(side_effect=OSError("disk failure")))

    with pytest.raises(StateError, match="atomic state commit failed"):
        store.commit(11)

    state_payload = json.loads((tmp_path / "state.json").read_text())
    assert state_payload["last_processed_message_id"] == 10


def test_commit_reports_durability_uncertainty_after_replace(tmp_path, monkeypatch):
    store = StateStore(tmp_path)
    store.bootstrap(10)
    monkeypatch.setattr(
        state_module,
        "_fsync_parent_directory",
        Mock(side_effect=OSError("directory sync failure")),
    )

    with pytest.raises(StateDurabilityError) as raised:
        store.commit(11)

    assert raised.value.checkpoint_may_have_advanced is True
    assert json.loads((tmp_path / "state.json").read_text())["last_processed_message_id"] == 11


def test_load_rejects_corrupt_state(tmp_path):
    (tmp_path / "state.json").write_text("not json", encoding="utf-8")

    with pytest.raises(StateError, match="invalid state"):
        StateStore(tmp_path).load()


def test_commit_cannot_move_checkpoint_backwards(tmp_path):
    store = StateStore(tmp_path)
    store.bootstrap(10)

    with pytest.raises(StateError, match="cannot move backwards"):
        store.commit(9)


def test_write_manifest_persists_run_details(tmp_path):
    store = StateStore(tmp_path)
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
    )

    store.write_manifest(manifest)

    assert json.loads(
        (tmp_path / "manifests" / "2026-07-20T01-02-03Z.json").read_text(
            encoding="utf-8"
        )
    ) == {
        "completed_at": "2026-07-20T01:03:04Z",
        "message_count": 4,
        "rules_hash": "abc123",
        "run_id": "2026-07-20T01-02-03Z",
        "started_at": "2026-07-20T01:02:03Z",
        "status": "delivered_uncommitted",
        "message_id_min": 10,
        "message_id_max": 13,
        "chunk_count": 2,
        "artifact_id": "digest.md",
        "delivery_state": "delivered",
        "summary_message_id": 101,
            "document_message_id": 102,
            "error_category": "state",
            "error_detail": None,
        }


def test_second_run_lock_is_rejected(tmp_path):
    with RunLock(tmp_path / "run.lock"):
        with pytest.raises(StateError, match="already running"):
            with RunLock(tmp_path / "run.lock"):
                pass
