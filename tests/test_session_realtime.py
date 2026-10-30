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
    assert manager.workers["nonexistent_profile"].status == "error"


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

