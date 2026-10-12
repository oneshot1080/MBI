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
    async def end_listener():
        manager._running = False

    app.realtime = AsyncMock(side_effect=end_listener)
    monkeypatch.setattr("mbi.runtime.session_realtime.build_profile_application", lambda *a, **kw: app)

    async def stop_retry(_):
        manager._running = False

    monkeypatch.setattr("mbi.runtime.session_realtime.asyncio.sleep", stop_retry)
    await manager._run_worker("mti")
    app.bootstrap.assert_not_awaited()
    app.realtime.assert_not_awaited()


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

    async def end_listener():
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
