"""Tests for startup plugin health checks, local auto-start, and clean shutdown."""

from __future__ import annotations

import asyncio
import os
import secrets
import socket
import sys
import time
from pathlib import Path

from starlette.testclient import TestClient

from api.app import app
from api.auth.store import (
    create_api_key,
    ensure_plugin_service_user,
    get_user_by_username,
    init_auth_db,
)
from api.plugin_manager import PluginLifecycleManager, is_local_base_url, resolve_local_command
from api.plugin_store import (
    approve_plugin_registration,
    get_plugin_raw,
    init_plugin_db,
    register_plugin_request,
    update_plugin,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _write_dummy_plugin_script(path: Path, port: int, plugin_id: str = "local-echo") -> Path:
    code = f"""
import json
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = {port}
PLUGIN_ID = {plugin_id!r}

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/mbi/health":
            body = json.dumps({{"status": "ok", "plugin_id": PLUGIN_ID, "version": "1.0.0"}}).encode("utf-8")
        elif self.path == "/mbi/manifest":
            body = json.dumps({{
                "protocol_version": "1.0",
                "plugin_id": PLUGIN_ID,
                "name": "Local Echo Plugin",
                "version": "1.0.0",
                "description": "Dummy local test plugin",
                "config_schema": [],
                "actions": [],
            }}).encode("utf-8")
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return

srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)

def _stop(*_args):
    raise SystemExit(0)

signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)
srv.serve_forever()
"""
    path.write_text(code.strip() + "\n", encoding="utf-8")
    return path


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _seed_approved_plugin(
    tmp_path: Path,
    *,
    plugin_id: str,
    base_url: str,
    local_path: str = "",
    local_command: str | list[str] | None = None,
    enabled: bool = True,
    auto_start: bool = True,
    approve: bool = True,
) -> None:
    init_auth_db()
    init_plugin_db()
    admin = get_user_by_username("admin")
    assert admin is not None
    from api.plugin_store import list_invite_codes

    invite = next(i["code"] for i in list_invite_codes(role="admin", user_id=int(admin["id"])) if i["status"] == "active")
    _, reg = register_plugin_request(
        plugin_id=plugin_id,
        base_url=base_url,
        manifest={"protocol_version": "1.0", "plugin_id": plugin_id, "name": plugin_id, "actions": []},
        invite_code=invite,
        local_path=local_path,
        local_command=local_command,
    )
    if approve:
        svc = ensure_plugin_service_user(plugin_id)
        key = create_api_key(int(svc["id"]), f"key {plugin_id}")
        approve_plugin_registration(reg["registration_id"], service_user_id=int(svc["id"]), api_key=key)
        update_plugin(plugin_id, enabled=enabled, auto_start=auto_start)


def test_is_local_base_url_and_resolve_command(tmp_path: Path):
    assert is_local_base_url("http://127.0.0.1:9102") is True
    assert is_local_base_url("http://localhost:9102") is True
    assert is_local_base_url("http://host.docker.internal:9102") is True
    assert is_local_base_url("https://plugin.partner.internal:9102") is False

    script = tmp_path / "my_plugin.py"
    script.write_text("print('ok')\n", encoding="utf-8")
    resolved_file = resolve_local_command(str(script))
    assert resolved_file is not None
    argv, cwd = resolved_file
    assert str(script.resolve()) in argv
    assert cwd == tmp_path.resolve()

    plugin_dir = tmp_path / "pkg"
    plugin_dir.mkdir()
    entry = plugin_dir / "plugin.py"
    entry.write_text("print('pkg')\n", encoding="utf-8")
    resolved_dir = resolve_local_command(str(plugin_dir))
    assert resolved_dir is not None
    assert str(entry.resolve()) in resolved_dir[0]
    assert resolved_dir[1] == plugin_dir.resolve()

    custom = resolve_local_command(str(script), f"{sys.executable} {script.name} --port 9109")
    assert custom == ([sys.executable, script.name, "--port", "9109"], tmp_path.resolve())

    # Relative executable argv[0] under cwd is resolved cleanly
    helper = tmp_path / "run_me.sh"
    helper.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    rel_cmd = resolve_local_command(str(tmp_path), "./run_me.sh --fast")
    assert rel_cmd == ([str(helper.resolve()), "--fast"], tmp_path.resolve())

    assert resolve_local_command(str(tmp_path / "does_not_exist.py")) is None


def test_startup_health_check_autostarts_local_plugin_and_guards_others(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("MBI_LOCAL_ROOT", str(tmp_path))
    port = _free_port()
    script = _write_dummy_plugin_script(tmp_path / "local_echo.py", port, "local-echo")
    blocked_script = _write_dummy_plugin_script(tmp_path / "blocked.py", _free_port(), "blocked")

    _seed_approved_plugin(
        tmp_path,
        plugin_id="local-echo",
        base_url=f"http://127.0.0.1:{port}",
        local_path=str(script),
        local_command=[sys.executable, str(script)],
        enabled=True,
        auto_start=True,
        approve=True,
    )
    # Disabled, auto_start=False, remote URL, and pending plugins must NOT be spawned
    _seed_approved_plugin(
        tmp_path,
        plugin_id="disabled-local",
        base_url=f"http://127.0.0.1:{_free_port()}",
        local_path=str(blocked_script),
        local_command=[sys.executable, str(blocked_script)],
        enabled=False,
        auto_start=True,
        approve=True,
    )
    _seed_approved_plugin(
        tmp_path,
        plugin_id="no-autostart",
        base_url=f"http://127.0.0.1:{_free_port()}",
        local_path=str(blocked_script),
        local_command=[sys.executable, str(blocked_script)],
        enabled=True,
        auto_start=False,
        approve=True,
    )
    _seed_approved_plugin(
        tmp_path,
        plugin_id="remote-plugin",
        base_url="https://192.0.2.10:9102",
        local_path=str(blocked_script),
        local_command=[sys.executable, str(blocked_script)],
        enabled=True,
        auto_start=True,
        approve=True,
    )
    _seed_approved_plugin(
        tmp_path,
        plugin_id="pending-plugin",
        base_url=f"http://127.0.0.1:{_free_port()}",
        local_path=str(blocked_script),
        local_command=[sys.executable, str(blocked_script)],
        approve=False,
    )

    async def _exercise():
        mgr = PluginLifecycleManager()
        try:
            summary = await mgr.check_and_autostart_all(health_timeout=0.5, start_wait_timeout=6.0)
            assert summary["local-echo"]["auto_started"] is True
            assert summary["local-echo"]["health"] == "online"
            rt = mgr.get_runtime_status("local-echo")
            assert rt["managed_running"] is True
            assert rt["managed_pid"] is not None

            for skipped in ("disabled-local", "no-autostart", "remote-plugin"):
                assert summary[skipped]["auto_started"] is False
                assert mgr.get_runtime_status(skipped)["managed_running"] is False
            assert "pending-plugin" not in summary

            row = get_plugin_raw("local-echo")
            assert row is not None
            assert row["last_health_status"] == "online"
            return int(rt["managed_pid"])
        finally:
            await mgr.shutdown()

    spawned_pid = asyncio.run(_exercise())
    assert not _pid_alive(spawned_pid)


def test_app_lifespan_autostarts_and_stops_local_plugin_and_admin_routes(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("MBI_LOCAL_ROOT", str(tmp_path))
    monkeypatch.setenv("MBI_AUTH_ENABLED", "1")
    # No literal password in the tree: a scanner cannot tell a fixture from a
    # real credential, and neither can a reader.
    monkeypatch.setenv("MBI_ADMIN_PASSWORD", secrets.token_urlsafe(16))
    monkeypatch.setenv("MBI_PLUGIN_STARTUP_CHECK", "1")

    port = _free_port()
    script = _write_dummy_plugin_script(tmp_path / "app_local.py", port, "app-local")
    _seed_approved_plugin(
        tmp_path,
        plugin_id="app-local",
        base_url=f"http://127.0.0.1:{port}",
        local_path=str(script),
        local_command=[sys.executable, str(script)],
        enabled=True,
        auto_start=True,
        approve=True,
    )

    admin = get_user_by_username("admin")
    assert admin is not None
    admin_key = create_api_key(int(admin["id"]), "admin lifecycle key")
    headers = {"X-API-Key": admin_key}

    managed_pid: int | None = None
    with TestClient(app) as client:
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            resp = client.get("/api/plugins", headers=headers)
            assert resp.status_code == 200
            plugin = next(p for p in resp.json()["plugins"] if p["plugin_id"] == "app-local")
            if plugin.get("managed_running") and plugin.get("health_status") == "online":
                managed_pid = plugin["managed_pid"]
                break
            time.sleep(0.15)

        assert managed_pid is not None
        assert plugin["local_path"] == str(script)
        assert plugin["auto_start"] is True

        # Admin stops managed process
        stop_resp = client.post("/api/plugins/app-local/stop", headers=headers)
        assert stop_resp.status_code == 200
        assert stop_resp.json()["stopped"] is True
        assert stop_resp.json()["plugin"]["managed_running"] is False
        assert not _pid_alive(managed_pid)

        # Admin starts it again manually and updates auto_start flag
        start_resp = client.post("/api/plugins/app-local/start", headers=headers)
        assert start_resp.status_code == 200
        assert start_resp.json()["started"] is True
        assert start_resp.json()["managed_running"] is True
        managed_pid = start_resp.json()["managed_pid"]

        upd = client.put("/api/plugins/app-local", json={"auto_start": False}, headers=headers)
        assert upd.status_code == 200
        assert upd.json()["plugin"]["auto_start"] is False

    assert managed_pid is not None
    assert not _pid_alive(managed_pid)
