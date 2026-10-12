"""In-process realtime session manager for local Windows runtime."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mbi.composition.application import build_profile_application
from mbi.configuration.loader import load_profile_config
from mbi.errors import CheckpointNotInitialized, ConfigError
from ui._lib.redaction import redact_text

logger = logging.getLogger("mbi.session_realtime")


@dataclass
class ProfileWorkerState:
    profile_id: str
    status: str = "stopped"  # stopped, starting, running, error, stopping
    error_message: str | None = None
    task: asyncio.Task[None] | None = None
    reason: str = "not_started"
    last_error_at: str | None = None
    retry_at: str | None = None


class SessionRealtimeManager:
    """Manages background realtime listeners during an interactive session."""

    def __init__(
        self,
        profile_ids: Sequence[str],
        environ: Mapping[str, str],
        config_root: Path | None = None,
    ) -> None:
        self._profile_ids = tuple(profile_ids)
        self._environ = environ
        self._config_root = config_root
        self._workers: dict[str, ProfileWorkerState] = {
            pid: ProfileWorkerState(profile_id=pid) for pid in self._profile_ids
        }
        self._running = False

    @property
    def workers(self) -> Mapping[str, ProfileWorkerState]:
        return self._workers

    def status_summary(self) -> dict[str, dict[str, str | None]]:
        return {
            pid: {
                "status": state.status,
                "error": redact_text(
                    state.error_message,
                    {
                        key: value
                        for key, value in self._environ.items()
                        if any(
                            marker in key.upper()
                            for marker in ("TOKEN", "SECRET", "PASSWORD", "API_HASH", "API_KEY")
                        )
                    },
                )
                if state.error_message
                else None,
                "reason": state.reason,
                "last_error_at": state.last_error_at,
                "retry_at": state.retry_at,
            }
            for pid, state in self._workers.items()
        }

    async def start(self) -> None:
        """Start realtime monitoring for configured, ready profiles."""
        if self._running:
            return
        self._running = True
        for pid in self._profile_ids:
            state = self._workers[pid]
            try:
                config_dir = (self._config_root or Path("config/profiles")) / pid
                cfg = load_profile_config(config_dir, self._environ)
                if not cfg.metadata.enabled:
                    state.status = "stopped"
                    state.reason = "profile_disabled"
                    state.error_message = "Profile is disabled"
                    logger.info("Skipping realtime for disabled profile %s", pid)
                    continue
            except (ConfigError, Exception) as exc:
                state.status = "error"
                state.reason = "invalid_config"
                state.last_error_at = datetime.now(UTC).isoformat()
                state.error_message = f"Profile config not ready: {exc}"
                logger.warning("Skipping realtime for profile %s: %s", pid, exc)
                continue

            state.status = "starting"
            state.reason = "connecting"
            state.task = asyncio.create_task(self._run_worker(pid))

    async def _run_worker(self, profile_id: str) -> None:
        state = self._workers[profile_id]
        retry_delay = 5.0
        while self._running:
            try:
                app = build_profile_application(
                    profile_id, self._environ, config_root=self._config_root
                )
                # Ensure checkpoint exists before listening, auto-bootstrapping if first run
                try:
                    app.current_checkpoint()
                except CheckpointNotInitialized:
                    logger.info(
                        "[%s] No checkpoint recorded, bootstrapping from latest message...",
                        profile_id,
                    )
                    await app.bootstrap()

                state.status = "running"
                state.reason = "listening"
                state.retry_at = None
                state.error_message = None
                retry_delay = 5.0
                logger.info("[%s] Realtime listener running.", profile_id)
                await app.realtime()
            except asyncio.CancelledError:
                state.status = "stopped"
                state.reason = "session_stopped"
                state.retry_at = None
                logger.info("[%s] Realtime listener stopped cleanly.", profile_id)
                raise
            except Exception as exc:
                if not self._running:
                    state.status = "stopped"
                    break
                state.status = "error"
                state.reason = "retrying"
                state.last_error_at = datetime.now(UTC).isoformat()
                state.retry_at = (datetime.now(UTC) + timedelta(seconds=retry_delay)).isoformat()
                state.error_message = f"{exc} (retrying in {int(retry_delay)}s)"
                logger.warning(
                    "[%s] Realtime listener encountered error: %s. Reconnecting in %ss...",
                    profile_id,
                    exc,
                    int(retry_delay),
                )
                try:
                    await asyncio.sleep(retry_delay)
                except asyncio.CancelledError:
                    state.status = "stopped"
                    raise
                retry_delay = min(retry_delay * 1.5, 60.0)
            finally:
                if not self._running and state.status not in ("stopped",):
                    state.status = "stopped"
                    state.reason = "session_stopped"
                    state.retry_at = None

    async def stop(self) -> None:
        """Gracefully stop all running profile listeners."""
        self._running = False
        active_tasks = []
        for state in self._workers.values():
            if state.task and not state.task.done():
                state.status = "stopping"
                state.task.cancel()
                active_tasks.append(state.task)
        if active_tasks:
            await asyncio.gather(*active_tasks, return_exceptions=True)
        for state in self._workers.values():
            if state.status == "stopping":
                state.status = "stopped"
            state.task = None
