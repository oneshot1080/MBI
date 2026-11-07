from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from mbi.runtime.session_realtime import SessionRealtimeManager


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["locked", "corrupt", "permission"])
async def test_state_failure_never_bootstraps(monkeypatch, failure):
    from unittest.mock import AsyncMock, Mock

    from mbi.errors import StateError
    manager = SessionRealtimeManager(["mti"], {})
    manager._running = True
    app = Mock()
    app.current_checkpoint.side_effect = StateError(failure)
    app.bootstrap = AsyncMock()
    async def end_listener(**_kwargs):
        manager._running = False

    app.realtime = AsyncMock(side_effect=end_listener)
    monkeypatch.setattr("mbi.runtime.session_realtime.build_profile_application", lambda *a, **kw: app)

    async def stop_retry(_):
        manager._running = False

    monkeypatch.setattr("mbi.runtime.session_realtime.asyncio.sleep", stop_retry)
    await manager._run_worker("mti")
    app.bootstrap.assert_not_awaited()
    app.realtime.assert_not_awaited()


@pytest.mark.asyncio
async def test_analysis_failure_degrades_with_long_delay_instead_of_hot_restart(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from mbi.errors import AnalysisError
    manager = SessionRealtimeManager(["mti"], {})
    manager._running = True
    app = Mock()
    app.realtime = AsyncMock(side_effect=AnalysisError("codex exited with status 1"))
    monkeypatch.setattr(
        "mbi.runtime.session_realtime.build_profile_application", lambda *a, **kw: app
    )
    delays: list[float] = []
    captured: dict[str, str] = {}

    async def stop_retry(delay):
        worker = manager.workers["mti"]
        captured["status"] = worker.status
        captured["reason"] = worker.reason
        delays.append(delay)
        manager._running = False

    monkeypatch.setattr("mbi.runtime.session_realtime.asyncio.sleep", stop_retry)
    await manager._run_worker("mti")
    assert delays and delays[0] >= 300
    assert captured == {"status": "degraded", "reason": "analysis_failed"}


@pytest.mark.asyncio
async def test_status_callback_surfaces_throttled_catch_up_reason(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    manager = SessionRealtimeManager(["mti"], {})
    manager._running = True
    app = Mock()
    captured: dict[str, str | None] = {}

    async def fake_realtime(*, status_callback=None):
        assert status_callback is not None
        status_callback("catch_up_throttled", "Đã xử lý 2000 tin trong một đợt catch-up")
        worker = manager.workers["mti"]
        captured.update(
            status=worker.status, reason=worker.reason, error=worker.error_message
        )
        manager._running = False

    app.realtime = AsyncMock(side_effect=fake_realtime)
    monkeypatch.setattr(
        "mbi.runtime.session_realtime.build_profile_application", lambda *a, **kw: app
    )

    await manager._run_worker("mti")

    assert captured == {
        "status": "running",
        "reason": "catch_up_throttled",
        "error": "Đã xử lý 2000 tin trong một đợt catch-up",
    }


def test_missing_checkpoint_has_specific_error(tmp_path):
    import mbi.errors as errors
    from mbi.adapters.state.checkpoint import FilesystemCheckpointRepository
    from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
    store = SQLiteOperationalStore(tmp_path / "state.sqlite")
    store.initialize()
    repositories = [FilesystemCheckpointRepository(tmp_path), store.checkpoints]
    for repository in repositories:
        with pytest.raises(errors.StateError) as caught:
            repository.load_required()
        assert type(caught.value).__name__ == "CheckpointNotInitialized"


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", [True, False])
async def test_checkpoint_bootstrap_only_when_missing(monkeypatch, missing):
    from unittest.mock import AsyncMock, Mock

    from mbi.errors import CheckpointNotInitialized
    manager = SessionRealtimeManager(["mti"], {})
    manager._running = True
    app = Mock()
    if missing:
        app.current_checkpoint.side_effect = CheckpointNotInitialized("missing")
    app.bootstrap = AsyncMock()

    async def end_listener(**_kwargs):
        manager._running = False

    app.realtime = AsyncMock(side_effect=end_listener)
    monkeypatch.setattr("mbi.runtime.session_realtime.build_profile_application", lambda *a, **kw: app)
    await manager._run_worker("mti")
    assert app.bootstrap.await_count == int(missing)


def test_worker_summary_includes_reason_and_redacts_errors():
    manager = SessionRealtimeManager(["mti"], {"MTI_API_HASH": "private-secret"})
    worker = manager.workers["mti"]
    worker.status = "error"
    worker.error_message = "failed private-secret"
    summary = manager.status_summary()["mti"]
    assert "private-secret" not in summary["error"]
    assert "reason" in summary
    assert "retry_at" in summary
    assert "last_error_at" in summary


@pytest.mark.asyncio
async def test_session_realtime_manager_handles_missing_profile_gracefully(tmp_path: Path) -> None:
    manager = SessionRealtimeManager(
        profile_ids=["nonexistent_profile"],
        environ={},
        config_root=tmp_path,
    )
    await manager.start()
    assert manager.workers["nonexistent_profile"].status == "error"
    assert "Profile config not ready" in (manager.workers["nonexistent_profile"].error_message or "")
    await manager.stop()


@pytest.mark.asyncio
async def test_session_realtime_manager_stop_is_idempotent() -> None:
    manager = SessionRealtimeManager(profile_ids=[], environ={})
    await manager.start()
    await manager.stop()
    await manager.stop()
    assert not manager._running


@pytest.mark.asyncio
async def test_session_realtime_manager_restart_profile() -> None:
    manager = SessionRealtimeManager(profile_ids=["nonexistent_profile"], environ={})
    await manager.start()
    await manager.restart_profile("nonexistent_profile")
    assert manager.workers["nonexistent_profile"].status == "error"
    assert "Profile config not ready" in (manager.workers["nonexistent_profile"].error_message or "")
    await manager.stop()


@pytest.mark.asyncio
async def test_uncertain_radar_loop(monkeypatch, tmp_path) -> None:
    manager = SessionRealtimeManager(
        profile_ids=["mti"],
        environ={"MBI_UNCERTAIN_REVIEW_INITIAL_DELAY": "0.01", "MBI_UNCERTAIN_REVIEW_INTERVAL_SECONDS": "0.05"},
    )
    mock_candidates = [
        {
            "message_id": 99999,
            "tier": "HIGH",
            "confidence": 0.98,
            "identifiers": ["CVE-2026-99999"],
            "products": ["MockVendor; MockProduct"],
            "malware": [],
            "reasons": ["Contains explicit CVE/GHSA identifier"],
            "published_at": "2026-10-31T00:00:00Z",
            "summary": "Mock vulnerability",
            "promote_command": "uv run python scripts/agent_ops.py promote --message-id 99999 --execute",
        }
    ]
    monkeypatch.setattr("mbi.runtime.session_realtime.scan_uncertain_observations", lambda *a, **kw: mock_candidates)
    monkeypatch.setattr(manager, "_resolve_db_path", lambda pid: tmp_path / "mock.sqlite")
    monkeypatch.setattr(manager, "_run_worker", lambda pid: asyncio.sleep(0.1))

    await manager.start()
    assert manager._uncertain_radar_task is not None
    await asyncio.sleep(0.04)

    radar = manager.uncertain_radar
    assert "mti" in radar
    assert radar["mti"]["candidates_count"] == 1
    assert radar["mti"]["high_tier_count"] == 1
    assert radar["mti"]["candidates"][0]["message_id"] == 99999

    await manager.stop()
    assert manager._uncertain_radar_task is None

def test_promote_observation_flow(tmp_path: Path) -> None:
    import json
    import sqlite3

    from mbi.adapters.state.incident_management import (
        promote_observation,
        scan_uncertain_observations,
    )

    db = tmp_path / "test-state.sqlite"
    conn = sqlite3.connect(db)
    conn.execute("""
        CREATE TABLE observations (
            message_id INTEGER PRIMARY KEY,
            incident_id TEXT,
            features_json TEXT,
            decision TEXT,
            audit_json TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE incidents (
            incident_id TEXT PRIMARY KEY,
            first_seen_at TEXT,
            last_seen_at TEXT,
            identity_json TEXT,
            current_facts_json TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE incident_sources (
            incident_id TEXT,
            message_id INTEGER,
            canonical_url TEXT,
            source_role TEXT,
            PRIMARY KEY (incident_id, message_id)
        )
    """)
    conn.execute("""
        CREATE TABLE incident_identities (
            incident_id TEXT,
            identity_key TEXT,
            rule_id TEXT,
            first_seen_at TEXT,
            last_seen_at TEXT,
            PRIMARY KEY (incident_id, identity_key)
        )
    """)
    conn.execute("""
        CREATE TABLE incident_revisions (
            revision_id TEXT PRIMARY KEY,
            incident_id TEXT,
            observed_at TEXT,
            material_facts_json TEXT,
            source_message_id INTEGER
        )
    """)

    feat = json.dumps({"identifiers": ["CVE-2026-1234"], "vendors_products": ["TestApp"], "facts": [{"type": "cve", "value": "CVE-2026-1234"}]})
    from datetime import UTC, datetime

    now_iso = datetime.now(UTC).isoformat()
    audit = json.dumps({"canonical_url": "https://example.com/advisory", "published_at": now_iso})
    conn.execute("INSERT INTO observations VALUES (101, NULL, ?, 'uncertain', ?)", (feat, audit))
    conn.commit()
    conn.close()

    # 1. Scan detects candidate
    cands = scan_uncertain_observations(db, hours=72)
    assert len(cands) == 1
    assert cands[0]["message_id"] == 101
    assert cands[0]["tier"] == "HIGH"
    assert cands[0]["canonical_url"] == "https://example.com/advisory"

    # 2. Promote creates incident
    result = promote_observation(db, 101)
    assert result["status"] == "success"
    assert result["incident_id"] == "inc-000101"

    # 3. Subsequent scan no longer lists it
    assert len(scan_uncertain_observations(db, hours=72)) == 0

