"""In-process realtime session manager for local and container runtime."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from mbi.adapters.publishing.telegram import TelegramNotifierConfig, create_telegram_notifier
from mbi.adapters.state.evening_digest import PublishEveningDigestUseCase
from mbi.adapters.state.incident_management import (
    auto_merge_eligible_uncertain,
    scan_uncertain_observations,
)
from mbi.adapters.state.morning_digest import LOCAL_TZ, PublishMorningDigestUseCase
from mbi.application.publishing.models import EveningDigestReport, MorningDigestReport
from mbi.composition.application import build_profile_application
from mbi.configuration.loader import load_profile_config
from mbi.errors import AnalysisError, CheckpointNotInitialized, ConfigError, ValidationError
from mbi.redaction import redact_text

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
        self._uncertain_radar: dict[str, dict[str, Any]] = {}
        self._uncertain_radar_task: asyncio.Task[None] | None = None
        self._morning_digest_task: asyncio.Task[None] | None = None
        self._evening_digest_task: asyncio.Task[None] | None = None

    @property
    def workers(self) -> Mapping[str, ProfileWorkerState]:
        return self._workers

    @property
    def uncertain_radar(self) -> Mapping[str, Any]:
        return self._uncertain_radar

    @property
    def morning_digest_task(self) -> asyncio.Task[None] | None:
        return self._morning_digest_task

    @property
    def evening_digest_task(self) -> asyncio.Task[None] | None:
        return self._evening_digest_task

    def _resolve_db_path(self, profile_id: str) -> Path:
        config_dir = (self._config_root or Path("config/profiles")) / profile_id
        try:
            cfg = load_profile_config(config_dir, self._environ)
            p = Path(cfg.runtime.database)
            if p.is_absolute():
                return p
            return Path.cwd() / p
        except Exception as exc:
            # A broken profile config must be loud, not silently redirected to
            # a fallback path that matches no real database.
            logger.error(
                "[%s] Resolving database path failed: profile config is unreadable: %s",
                profile_id,
                exc,
            )
            raise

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

        uncertain_enabled = self._environ.get("MBI_UNCERTAIN_REVIEW_ENABLED", "1").lower() in ("1", "true", "yes")
        auto_interval = float(self._environ.get("MBI_UNCERTAIN_REVIEW_INTERVAL_SECONDS", "1800"))
        if uncertain_enabled and auto_interval > 0 and self._profile_ids and self._uncertain_radar_task is None:
            self._uncertain_radar_task = asyncio.create_task(self._run_uncertain_review_loop())

        morning_enabled = self._environ.get("MBI_MORNING_DIGEST_ENABLED", "1").lower() in ("1", "true", "yes")
        if morning_enabled and self._profile_ids and self._morning_digest_task is None:
            self._morning_digest_task = asyncio.create_task(self._run_morning_digest_loop())

        evening_enabled = self._environ.get("MBI_EVENING_DIGEST_ENABLED", "1").lower() in ("1", "true", "yes")
        if evening_enabled and self._profile_ids and self._evening_digest_task is None:
            self._evening_digest_task = asyncio.create_task(self._run_evening_digest_loop())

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
        if self._uncertain_radar_task and not self._uncertain_radar_task.done():
            self._uncertain_radar_task.cancel()
            active_tasks.append(self._uncertain_radar_task)
        if self._morning_digest_task and not self._morning_digest_task.done():
            self._morning_digest_task.cancel()
            active_tasks.append(self._morning_digest_task)
        if self._evening_digest_task and not self._evening_digest_task.done():
            self._evening_digest_task.cancel()
            active_tasks.append(self._evening_digest_task)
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
        self._uncertain_radar_task = None
        self._morning_digest_task = None
        self._evening_digest_task = None

    async def _run_uncertain_review_loop(self) -> None:
        """Periodically review uncertain observations across active profiles every 30 minutes."""
        init_delay = float(self._environ.get("MBI_UNCERTAIN_REVIEW_INITIAL_DELAY", "5.0"))
        try:
            await asyncio.sleep(init_delay)
        except asyncio.CancelledError:
            return

        interval = float(self._environ.get("MBI_UNCERTAIN_REVIEW_INTERVAL_SECONDS", "1800"))
        while self._running:
            for pid in self._profile_ids:
                try:
                    db_path = self._resolve_db_path(pid)
                    merge_res = auto_merge_eligible_uncertain(
                        db_path, profile=pid, execute=True, create_backup=False
                    )
                    if merge_res.get("merged_observations_count", 0) > 0:
                        logger.info(
                            "[%s] [AutoMerge] Automatically merged %d uncertain observations into existing incidents.",
                            pid,
                            merge_res["merged_observations_count"],
                        )
                except Exception as exc:
                    logger.warning("[%s] [AutoMerge] Auto-merge failed: %s", pid, exc)

                radar = self.refresh_uncertain_radar(pid)
                if radar:
                    high_tier = [c for c in radar.get("candidates", []) if c.get("tier") == "HIGH"]
                    if high_tier:
                        top_items = "; ".join(
                            f"#{c['message_id']} ({', '.join(c['identifiers'] or c['products'][:1])})"
                            for c in high_tier[:3]
                        )
                        logger.warning(
                            "[%s] [UncertainRadar] Found %d HIGH-tier uncertain observations: %s",
                            pid,
                            len(high_tier),
                            top_items,
                        )
                    else:
                        logger.info(
                            "[%s] [UncertainRadar] Periodic review completed (%d candidates).",
                            pid,
                            radar.get("candidates_count", 0),
                        )

            try:
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                break

    def refresh_uncertain_radar(self, profile_id: str | None = None) -> dict[str, Any] | None:
        """Immediately re-scan uncertain observations and update the in-memory radar cache."""
        target_pids = [profile_id] if profile_id else list(self._profile_ids)
        interval = float(self._environ.get("MBI_UNCERTAIN_REVIEW_INTERVAL_SECONDS", "0"))
        last_result = None
        for pid in target_pids:
            try:
                db_path = self._resolve_db_path(pid)
                candidates = scan_uncertain_observations(db_path, hours=72, limit=20)
                now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
                next_iso = (datetime.now(UTC) + timedelta(seconds=interval)).isoformat().replace("+00:00", "Z") if interval > 0 else None
                high_tier = [c for c in candidates if c.get("tier") == "HIGH"]

                radar_data = {
                    "profile_id": pid,
                    "last_run_at": now_iso,
                    "next_run_at": next_iso,
                    "interval_seconds": interval,
                    "mode": "periodic" if interval > 0 else "manual",
                    "candidates_count": len(candidates),
                    "high_tier_count": len(high_tier),
                    "candidates": candidates,
                }
                self._uncertain_radar[pid] = radar_data
                last_result = radar_data
            except Exception as exc:
                logger.warning("[%s] [UncertainRadar] Review failed: %s", pid, exc)
        return last_result

    def remove_candidate_from_radar(self, profile_id: str, message_id: int) -> None:
        """Immediately remove a promoted or dismissed observation from in-memory radar cache."""
        if profile_id in self._uncertain_radar:
            radar = self._uncertain_radar[profile_id]
            radar["candidates"] = [c for c in radar.get("candidates", []) if c.get("message_id") != message_id]
            radar["candidates_count"] = len(radar["candidates"])
            radar["high_tier_count"] = len([c for c in radar["candidates"] if c.get("tier") == "HIGH"])


    def _resolve_telegram_config(self, profile_id: str) -> TelegramNotifierConfig | None:
        """Resolve Telegram bot credentials for the profile from env or configuration."""
        env_prefix = profile_id.upper().replace("-", "_")
        bot_token = self._environ.get(f"{env_prefix}_BOT_TOKEN")
        chat_id = self._environ.get(f"{env_prefix}_DESTINATION_CHAT")
        if bot_token and chat_id:
            return TelegramNotifierConfig(bot_token=bot_token, destination_chat=chat_id)
        try:
            config_dir = (self._config_root or Path("config/profiles")) / profile_id
            cfg = load_profile_config(config_dir, self._environ)
            tg = cfg.providers.get("telegram")
            if tg and isinstance(tg, dict):
                tok = tg.get("bot_token")
                dst = tg.get("destination_chat")
                if tok and dst:
                    return TelegramNotifierConfig(bot_token=str(tok), destination_chat=str(dst))
        except Exception:
            pass
        return None

    async def publish_morning_digest_for_profile(
        self,
        profile_id: str,
        start_time: datetime | str | None = None,
        end_time: datetime | str | None = None,
    ) -> MorningDigestReport | None:
        """Compile and send 08:00 AM threat digest for a specific profile."""
        db_path = self._resolve_db_path(profile_id)
        if not db_path.is_file():
            logger.warning("[%s] Morning digest skipped: database not found at %s", profile_id, db_path)
            return None

        cfg = self._resolve_telegram_config(profile_id)
        if cfg is None:
            logger.info("[%s] Telegram notifier not configured for morning digest", profile_id)
            return None

        import aiohttp
        use_case = PublishMorningDigestUseCase(db_path)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60.0)) as http:
            notifier = create_telegram_notifier(cfg, http=http)
            report = await use_case.execute(notifier, start_time=start_time, end_time=end_time)
            return report

    def _resolve_digest_schedule_hm(
        self, field: str, default_hour: int, default_minute: int
    ) -> tuple[int, int]:
        """Read morning_report_at / evening_report_at from the active profile's settings.toml/service.toml."""
        from mbi.configuration.loader import read_profile_section

        profiles_root = self._config_root or Path("config/profiles")
        for pid in self._profile_ids:
            service = read_profile_section(profiles_root / pid, "service")
            realtime = service.get("realtime") if isinstance(service, dict) else None
            raw_val = realtime.get(field) if isinstance(realtime, dict) else None
            if isinstance(raw_val, str) and ":" in raw_val:
                try:
                    parts = raw_val.strip().split(":", 1)
                    hour, minute = int(parts[0]), int(parts[1])
                    if 0 <= hour <= 23 and 0 <= minute <= 59:
                        return hour, minute
                except ValueError:
                    pass
        return default_hour, default_minute

    async def _run_morning_digest_loop(self) -> None:
        """Periodically triggers daily morning digest at configured morning_report_at (default 08:00)."""
        logger.info("[SessionRealtime] Morning digest scheduler started.")
        while self._running:
            hour, minute = self._resolve_digest_schedule_hm("morning_report_at", 8, 0)
            now = datetime.now(LOCAL_TZ)
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            sleep_seconds = (target - now).total_seconds()
            logger.info(
                "[SessionRealtime] Next morning digest scheduled at %s (in %.1f hours)",
                target.strftime("%Y-%m-%d %H:%M:%S"),
                sleep_seconds / 3600.0,
            )
            try:
                await asyncio.sleep(sleep_seconds)
            except asyncio.CancelledError:
                break

            if not self._running:
                break

            for pid in self._profile_ids:
                try:
                    await self.publish_morning_digest_for_profile(pid)
                except Exception as exc:
                    logger.error("[%s] Failed to execute morning digest: %s", pid, exc, exc_info=True)

            try:
                await asyncio.sleep(65.0)
            except asyncio.CancelledError:
                break

    async def publish_evening_digest_for_profile(
        self,
        profile_id: str,
        start_time: datetime | str | None = None,
        end_time: datetime | str | None = None,
    ) -> EveningDigestReport | None:
        """Compile and send 18:00 PM threat digest for a specific profile."""
        db_path = self._resolve_db_path(profile_id)
        if not db_path.is_file():
            logger.warning("[%s] Evening digest skipped: database not found at %s", profile_id, db_path)
            return None

        cfg = self._resolve_telegram_config(profile_id)
        if cfg is None:
            logger.info("[%s] Telegram notifier not configured for evening digest", profile_id)
            return None

        import aiohttp
        use_case = PublishEveningDigestUseCase(db_path)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60.0)) as http:
            notifier = create_telegram_notifier(cfg, http=http)
            report = await use_case.execute(notifier, start_time=start_time, end_time=end_time)
            return report

    async def _run_evening_digest_loop(self) -> None:
        """Periodically triggers daily evening digest at configured evening_report_at (default 18:00)."""
        logger.info("[SessionRealtime] Evening digest scheduler started.")
        while self._running:
            hour, minute = self._resolve_digest_schedule_hm("evening_report_at", 18, 0)
            now = datetime.now(LOCAL_TZ)
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            sleep_seconds = (target - now).total_seconds()
            logger.info(
                "[SessionRealtime] Next evening digest scheduled at %s (in %.1f hours)",
                target.strftime("%Y-%m-%d %H:%M:%S"),
                sleep_seconds / 3600.0,
            )
            try:
                await asyncio.sleep(sleep_seconds)
            except asyncio.CancelledError:
                break

            if not self._running:
                break

            for pid in self._profile_ids:
                try:
                    await self.publish_evening_digest_for_profile(pid)
                except Exception as exc:
                    logger.error("[%s] Failed to execute evening digest: %s", pid, exc, exc_info=True)

            try:
                await asyncio.sleep(65.0)
            except asyncio.CancelledError:
                break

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

