"""Lifecycle manager for checking plugin health and auto-starting local plugins."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shlex
import shutil
import signal
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from mbi_api.plugin_store import get_plugin_db_path, list_plugins_raw, update_plugin

logger = logging.getLogger("mbi_api.plugin_manager")

LOCAL_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0", "host.docker.internal"})
_ENTRYPOINT_CANDIDATES = ("plugin.py", "main.py", "app.py")


def is_local_base_url(base_url: str) -> bool:
    """Return True when base_url targets the local host (or Docker host gateway)."""
    if not base_url:
        return False
    try:
        host = (urlparse(base_url).hostname or "").strip().lower()
    except Exception:
        return False
    return host in LOCAL_HOSTNAMES


def _resolve_python_script_cmd(script_path: Path, cwd: Path) -> list[str]:
    """Pick the most appropriate Python interpreter / runner for a local .py entrypoint."""
    venv_py = cwd / ".venv" / "bin" / "python"
    if venv_py.is_file() and os.access(venv_py, os.X_OK):
        return [str(venv_py), str(script_path)]
    if (cwd / "pyproject.toml").is_file() and shutil.which("uv"):
        return ["uv", "run", str(script_path)]
    return [sys.executable, str(script_path)]


def _pick_directory_entrypoint(directory: Path) -> Path | None:
    for name in _ENTRYPOINT_CANDIDATES:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    plugin_files = sorted(directory.glob("*_plugin.py"))
    if len(plugin_files) == 1 and plugin_files[0].is_file():
        return plugin_files[0]
    return None


def resolve_local_command(local_path: str, local_command: str = "") -> tuple[list[str], Path] | None:
    """Resolve an executable argv list and working directory for a registered local path.

    Returns None if the path does not exist on this machine or cannot be safely resolved.
    """
    raw_path = (local_path or "").strip()
    if not raw_path:
        return None
    target = Path(raw_path).expanduser().resolve()
    if not target.exists():
        return None

    cwd = target.parent if target.is_file() else target
    raw_cmd = (local_command or "").strip()
    if raw_cmd:
        try:
            if raw_cmd.startswith("["):
                parsed = json.loads(raw_cmd)
                argv = [str(part) for part in parsed if str(part)] if isinstance(parsed, list) else []
            else:
                argv = shlex.split(raw_cmd)
        except Exception:
            return None
        if not argv:
            return None
        first = Path(argv[0])
        if not first.is_absolute():
            rel = (cwd / first).resolve()
            if rel.exists():
                argv[0] = str(rel)
        return argv, cwd

    if target.is_file():
        if target.suffix == ".py":
            return _resolve_python_script_cmd(target, cwd), cwd
        if os.access(target, os.X_OK):
            return [str(target)], cwd
        return None

    entrypoint = _pick_directory_entrypoint(target)
    if entrypoint is None:
        return None
    return _resolve_python_script_cmd(entrypoint, target), target


class PluginLifecycleManager:
    """Checks plugin health on MBI startup and manages locally spawned plugin processes."""

    def __init__(self, *, db_path: Path | None = None) -> None:
        self._db_path = db_path
        self._processes: dict[str, asyncio.subprocess.Process] = {}
        self._log_handles: dict[str, Any] = {}
        self._log_paths: dict[str, Path] = {}
        self._startup_task: asyncio.Task[Any] | None = None
        self._lock = asyncio.Lock()

    def _log_dir(self) -> Path:
        base_dir = (self._db_path.parent if self._db_path is not None else get_plugin_db_path().parent)
        log_dir = base_dir / "plugin_logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        return log_dir

    def get_runtime_status(self, plugin_id: str) -> dict[str, Any]:
        proc = self._processes.get(plugin_id)
        running = proc is not None and proc.returncode is None
        log_path = self._log_paths.get(plugin_id)
        return {
            "managed_running": running,
            "managed_pid": int(proc.pid) if running and proc and proc.pid else None,
            "log_file": str(log_path) if log_path else None,
        }

    async def check_plugin_health(
        self, row: dict[str, Any], *, timeout: float = 4.0  # noqa: ASYNC109 - aiohttp timeout
    ) -> tuple[str, dict[str, Any] | None]:
        from mbi_api.routes.plugins import _fetch_remote_manifest_and_health

        return await _fetch_remote_manifest_and_health(
            str(row["base_url"]),
            str(row.get("invoke_secret") or ""),
            timeout=timeout,
        )

    def _close_log_handle(self, plugin_id: str) -> None:
        handle = self._log_handles.pop(plugin_id, None)
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass

    async def start_local_plugin(
        self,
        row: dict[str, Any],
        *,
        wait_timeout: float = 12.0,
        poll_interval: float = 0.4,
    ) -> tuple[bool, str]:
        """Spawn an approved, enabled local plugin and wait briefly until /mbi/health answers."""
        plugin_id = str(row["plugin_id"])
        if row.get("status") != "approved" or not bool(row.get("enabled")):
            return False, str(row.get("last_health_status") or "offline")

        local_path = str(row.get("local_path") or "").strip()
        local_command = str(row.get("local_command") or "").strip()
        if not local_path or not is_local_base_url(str(row.get("base_url") or "")):
            return False, "offline"

        resolved = resolve_local_command(local_path, local_command)
        if resolved is None:
            logger.warning(
                "Plugin '%s' has unresolvable local_path=%r; skipping auto-start",
                plugin_id,
                local_path,
            )
            update_plugin(plugin_id, health_status="offline", db_path=self._db_path)
            return False, "offline"

        argv, cwd = resolved
        async with self._lock:
            existing = self._processes.get(plugin_id)
            if existing is None or existing.returncode is not None:
                self._close_log_handle(plugin_id)
                log_path = self._log_dir() / f"{plugin_id}.log"
                log_fp = log_path.open("a", encoding="utf-8")
                env = dict(os.environ)
                env.setdefault("MBI_URL", f"http://127.0.0.1:{os.environ.get('MBI_PORT', '8501')}")
                try:
                    proc = await asyncio.create_subprocess_exec(
                        *argv,
                        cwd=str(cwd),
                        stdout=log_fp,
                        stderr=asyncio.subprocess.STDOUT,
                        env=env,
                        start_new_session=True,
                    )
                except Exception as exc:
                    log_fp.close()
                    logger.warning("Failed to launch local plugin '%s' (%s): %s", plugin_id, argv, exc)
                    update_plugin(plugin_id, health_status="offline", db_path=self._db_path)
                    return False, "offline"
                self._processes[plugin_id] = proc
                self._log_handles[plugin_id] = log_fp
                self._log_paths[plugin_id] = log_path
                logger.info(
                    "Started local plugin '%s' (pid=%s, cmd=%s, cwd=%s, log=%s)",
                    plugin_id,
                    proc.pid,
                    argv,
                    cwd,
                    log_path,
                )
            proc = self._processes[plugin_id]

        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.5, wait_timeout)
        health_status = "offline"
        manifest: dict[str, Any] | None = None

        while True:
            health_status, manifest = await self.check_plugin_health(row, timeout=2.0)
            if health_status == "online":
                break
            if proc.returncode is not None:
                logger.warning(
                    "Local plugin '%s' exited early with code %s",
                    plugin_id,
                    proc.returncode,
                )
                break
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            await asyncio.sleep(min(poll_interval, remaining))

        update_plugin(plugin_id, manifest=manifest, health_status=health_status, db_path=self._db_path)
        return health_status == "online", health_status

    async def stop_local_plugin(self, plugin_id: str, *, grace_seconds: float = 5.0) -> bool:
        """Stop a locally spawned plugin process group cleanly."""
        proc = self._processes.pop(plugin_id, None)
        if proc is None:
            self._close_log_handle(plugin_id)
            return False

        try:
            if proc.returncode is None:
                try:
                    pgid = os.getpgid(proc.pid)
                    os.killpg(pgid, signal.SIGTERM)
                except Exception:
                    proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=grace_seconds)
                except asyncio.TimeoutError:
                    try:
                        pgid = os.getpgid(proc.pid)
                        os.killpg(pgid, signal.SIGKILL)
                    except Exception:
                        proc.kill()
                    await proc.wait()
                logger.info("Stopped local plugin '%s' (pid=%s)", plugin_id, proc.pid)
            return True
        finally:
            self._close_log_handle(plugin_id)

    async def _check_or_start_row(
        self,
        row: dict[str, Any],
        *,
        health_timeout: float,
        start_wait_timeout: float,
    ) -> dict[str, Any]:
        pid = str(row["plugin_id"])
        health_status, manifest = await self.check_plugin_health(row, timeout=health_timeout)
        if health_status == "online":
            update_plugin(pid, manifest=manifest, health_status="online", db_path=self._db_path)
            return {"plugin_id": pid, "health": "online", "auto_started": False}

        local_path = str(row.get("local_path") or "").strip()
        can_autostart = (
            bool(row.get("enabled"))
            and bool(row.get("auto_start", 1))
            and bool(local_path)
            and Path(local_path).expanduser().exists()
            and is_local_base_url(str(row.get("base_url") or ""))
        )
        if can_autostart:
            started, final_health = await self.start_local_plugin(row, wait_timeout=start_wait_timeout)
            return {"plugin_id": pid, "health": final_health, "auto_started": started}

        update_plugin(pid, health_status=health_status, db_path=self._db_path)
        return {"plugin_id": pid, "health": health_status, "auto_started": False}

    async def check_and_autostart_all(
        self,
        *,
        health_timeout: float = 4.0,
        start_wait_timeout: float = 12.0,
    ) -> dict[str, dict[str, Any]]:
        """Check health of all approved plugins; auto-start unreachable enabled local plugins."""
        rows = list_plugins_raw(status="approved", db_path=self._db_path)
        if not rows:
            return {}

        tasks = [
            self._check_or_start_row(
                row,
                health_timeout=health_timeout,
                start_wait_timeout=start_wait_timeout,
            )
            for row in rows
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        summary: dict[str, dict[str, Any]] = {}
        for row, res in zip(rows, results):
            pid = str(row["plugin_id"])
            if isinstance(res, Exception):
                logger.warning("Startup health check failed for plugin '%s': %s", pid, res)
                summary[pid] = {"plugin_id": pid, "health": "offline", "auto_started": False, "error": str(res)}
            else:
                summary[pid] = res

        online_count = sum(1 for item in summary.values() if item.get("health") == "online")
        started_count = sum(1 for item in summary.values() if item.get("auto_started"))
        logger.info(
            "Startup plugin health check complete: total=%d, online=%d, auto_started=%d",
            len(summary),
            online_count,
            started_count,
        )
        return summary

    def start_in_background(self) -> asyncio.Task[Any]:
        if self._startup_task is not None and not self._startup_task.done():
            return self._startup_task
        self._startup_task = asyncio.create_task(self.check_and_autostart_all())
        return self._startup_task

    async def shutdown(self) -> None:
        if self._startup_task is not None and not self._startup_task.done():
            self._startup_task.cancel()
            try:
                await self._startup_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.debug("Plugin startup task finished with error on shutdown: %s", exc)
        plugin_ids = list(self._processes.keys())
        if plugin_ids:
            await asyncio.gather(*(self.stop_local_plugin(pid) for pid in plugin_ids), return_exceptions=True)
