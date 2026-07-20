from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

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


def test_concurrent_bootstrap_allows_only_one_initializer(tmp_path, monkeypatch):
    store = StateStore(tmp_path)
    original_exists = Path.exists
    release_first_check = threading.Event()
    checks = 0
    checks_lock = threading.Lock()

    def synchronized_missing(path):
        if path == store.state_path:
            nonlocal checks
            with checks_lock:
                checks += 1
                check_number = checks
            if check_number == 1:
                release_first_check.wait(timeout=1)
                return False
            release_first_check.set()
        return original_exists(path)

    monkeypatch.setattr(Path, "exists", synchronized_missing)
    outcomes: list[object] = []

    def bootstrap(latest_id):
        try:
            outcomes.append(store.bootstrap(latest_id))
        except StateError as error:
            outcomes.append(error)

    first = threading.Thread(target=bootstrap, args=(900,))
    second = threading.Thread(target=bootstrap, args=(901,))
    first.start()
    second.start()
    first.join()
    second.join()

    assert sum(isinstance(outcome, StateError) for outcome in outcomes) == 1
    assert sum(not isinstance(outcome, StateError) for outcome in outcomes) == 1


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
    monkeypatch.setattr(state_module.os, "name", "posix")
    monkeypatch.setattr(state_module.os, "open", Mock(return_value=123))
    monkeypatch.setattr(state_module.os, "close", Mock())
    monkeypatch.setattr(
        state_module.os,
        "fsync",
        Mock(side_effect=[None, OSError("directory sync failure")]),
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
    }


def test_second_run_lock_is_rejected(tmp_path):
    with RunLock(tmp_path / "run.lock"):
        with pytest.raises(StateError, match="already running"):
            with RunLock(tmp_path / "run.lock"):
                pass
