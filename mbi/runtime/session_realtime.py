"""In-process realtime session manager for local Windows runtime."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mbi.composition.application import build_profile_application
from mbi.configuration.loader import load_profile_config
from mbi.errors import AnalysisError, CheckpointNotInitialized, ConfigError, ValidationError
from ui._lib.redaction import redact_text

logger = logging.getLogger("mbi.session_realtime")

_ANALYSIS_RETRY_START_SECONDS = 300.0
_ANALYSIS_RETRY_MAX_SECONDS = 3600.0
_ANALYSIS_RETRY_RESET_SECONDS = 3600.0


@dataclass
class ProfileWorkerState:
    profile_id: str
    status: str = "stopped"  # stopped, starting, running, degraded, error, stopping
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
        analysis_delay = _ANALYSIS_RETRY_START_SECONDS
        analysis_failed_at: float | None = None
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
                await app.realtime(status_callback=self._status_callback(state))
                analysis_delay = _ANALYSIS_RETRY_START_SECONDS
                analysis_failed_at = None
            except asyncio.CancelledError:
                state.status = "stopped"
                state.reason = "session_stopped"
                state.retry_at = None
                logger.info("[%s] Realtime listener stopped cleanly.", profile_id)
                raise
            except (AnalysisError, ValidationError) as exc:
                if not self._running:
                    state.status = "stopped"
                    break
                now = time.monotonic()
                if (
                    analysis_failed_at is not None
                    and now - analysis_failed_at > _ANALYSIS_RETRY_RESET_SECONDS
                ):
                    analysis_delay = _ANALYSIS_RETRY_START_SECONDS
                analysis_failed_at = now
                state.status = "degraded"
                state.reason = "analysis_failed"
                state.last_error_at = datetime.now(UTC).isoformat()
                state.retry_at = (
                    datetime.now(UTC) + timedelta(seconds=analysis_delay)
                ).isoformat()
                state.error_message = f"{exc} (analysis retry in {int(analysis_delay)}s)"
                logger.warning(
                    "[%s] Analysis failed: %s. Retrying catch-up in %ss without "
                    "restarting the source listener.",
                    profile_id,
                    exc,
                    int(analysis_delay),
                )
                try:
                    await asyncio.sleep(analysis_delay)
                except asyncio.CancelledError:
                    state.status = "stopped"
                    raise
                analysis_delay = min(analysis_delay * 2, _ANALYSIS_RETRY_MAX_SECONDS)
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

    @staticmethod
    def _status_callback(state: ProfileWorkerState) -> Callable[[str, str | None], None]:
        def apply(reason: str, message: str | None) -> None:
            state.status = "running"
            state.reason = reason
            state.error_message = message
            state.retry_at = None

        return apply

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

    async def restart_profile(self, profile_id: str) -> None:
        """Hot-reload a single profile listener with updated configuration and rules."""
        if profile_id not in self._workers:
            self._workers[profile_id] = ProfileWorkerState(profile_id=profile_id)
        if profile_id not in self._profile_ids:
            self._profile_ids = (*self._profile_ids, profile_id)
        state = self._workers[profile_id]

        if state.task and not state.task.done():
            state.status = "stopping"
            state.task.cancel()
            try:
                await state.task
            except (asyncio.CancelledError, Exception):
                pass
            state.task = None

        if not self._running:
            state.status = "stopped"
            state.reason = "session_stopped"
            return

        try:
            config_dir = (self._config_root or Path("config/profiles")) / profile_id
            cfg = load_profile_config(config_dir, self._environ)
            if not cfg.metadata.enabled:
                state.status = "stopped"
                state.reason = "profile_disabled"
                state.error_message = "Profile is disabled"
                logger.info("Profile %s is disabled after config reload", profile_id)
                return
        except Exception as exc:
            state.status = "error"
            state.reason = "invalid_config"
            state.last_error_at = datetime.now(UTC).isoformat()
            state.error_message = f"Profile config not ready: {exc}"
            logger.warning("Reload failed for profile %s: %s", profile_id, exc)
            return

        state.status = "starting"
        state.reason = "connecting"
        state.error_message = None
        state.retry_at = None
        state.task = asyncio.create_task(self._run_worker(profile_id))
        logger.info("[%s] Realtime listener restarted with refreshed configuration.", profile_id)

