"""Main Starlette ASGI application for MBI Admin API."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
)
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles

from api.auth import MbiAuthBackend, RBACMiddleware, SecurityHeadersMiddleware, init_auth_db
from api.plugin_manager import PluginLifecycleManager
from api.routes.agent_ops import (
    batch_merge_ops_duplicates,
    clean_ops_roundup,
    get_ops_health,
    list_ops_observations,
    merge_ops_incidents,
    promote_ops_observation,
    publish_ops_evening_digest,
    publish_ops_morning_digest,
    reset_ops_checkpoint,
    review_ops_uncertain,
    scan_ops_duplicates,
    test_ops_alert,
    vacuum_ops_database,
)
from api.routes.auth import (
    auth_admin_reset_password,
    auth_change_password,
    auth_create_api_key,
    auth_create_user,
    auth_create_user_api_key,
    auth_delete_user,
    auth_list_user_api_keys,
    auth_list_users,
    auth_login,
    auth_logout,
    auth_me,
    auth_revoke_api_key,
    auth_update_user_role,
    auth_update_user_status,
)
from api.routes.config import (
    get_config_file,
    get_profile_config,
    get_profile_prompts,
    list_config_files,
    update_config_file,
    update_profile_config,
    update_profile_prompts,
)
from api.routes.docs import get_doc_file, list_docs
from api.routes.incidents import (
    api_merge_incidents,
    api_split_incident,
    get_incident,
    incident_workflow,
    list_incidents,
)
from api.routes.operations import (
    get_job,
    list_jobs,
    list_profile_operations,
    list_specs,
    run_operation,
    run_profile_operation,
)
from api.routes.plugins import (
    approve_plugin,
    approve_plugin_notification_telegram_route,
    assign_plugin_invite_route,
    claim_plugin,
    create_plugin_invites_route,
    delete_plugin_route,
    download_plugin_notification_artifact_route,
    download_plugin_run_artifact,
    get_plugin_run_route,
    ingest_plugin_notification_route,
    list_plugin_invites_route,
    list_plugin_notifications_route,
    list_plugin_runs_route,
    list_plugins,
    mark_all_plugin_notifications_read_route,
    mark_plugin_notification_read_route,
    plugin_assignments_route,
    plugin_run_callback,
    plugin_sdk_bundle_route,
    plugin_sdk_version_route,
    plugin_self_manifest,
    refresh_plugin_route,
    register_plugin,
    reject_plugin,
    reject_plugin_notification_route,
    revoke_plugin_invite_route,
    run_plugin_action,
    start_local_plugin_route,
    stop_local_plugin_route,
    update_plugin_route,
)
from api.routes.profiles import (
    create_profile,
    get_profile_by_id,
    get_profile_status,
    list_profiles,
    profile_delete_preflight,
    remove_profile,
    update_profile,
)
from api.routes.reports import (
    draft_report,
    list_profile_reports,
    render_report,
    scrape_content,
    vt_lookup_iocs,
)
from api.routes.rules import (
    add_catalog_entry,
    add_rule_entry,
    delete_catalog_entry,
    delete_rule_entry,
    get_raw_rules,
    get_rules_data,
    save_raw_rules,
    toggle_rule_entry,
    update_catalog_entry,
    update_rule_entry,
)
from api.routes.sent_messages import get_sent_message_detail, list_sent_messages
from api.routes.telemetry import get_telemetry
from mbi.local_runtime import is_local_bundle
from mbi.runtime.session_realtime import SessionRealtimeManager

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_FRONTEND_DIST = _PROJECT_ROOT / "ui" / "frontend" / "dist"



def _offline_radar_manager(request: Request, profile_id: str | None = None) -> SessionRealtimeManager:
    """Return a non-network local radar scanner when realtime listeners are disabled."""
    cached: SessionRealtimeManager | None = getattr(request.app.state, "offline_radar_manager", None)
    if cached is not None:
        return cached
    profiles_str = os.environ.get("MBI_REALTIME_PROFILES", "mti")
    profile_ids = [p.strip() for p in profiles_str.split(",") if p.strip()]
    if profile_id and profile_id not in profile_ids:
        profile_ids.append(profile_id)
    config_root = Path(os.environ.get("MBI_CONFIG_ROOT", "config/profiles"))
    cached = SessionRealtimeManager(profile_ids, os.environ, config_root=config_root)
    request.app.state.offline_radar_manager = cached
    return cached


async def get_realtime_status(request: Request) -> JSONResponse:
    """Status of in-process session realtime monitoring and periodic uncertain radar."""
    manager: SessionRealtimeManager | None = getattr(request.app.state, "realtime_manager", None)
    if manager is None:
        offline: SessionRealtimeManager | None = getattr(request.app.state, "offline_radar_manager", None)
        return JSONResponse({
            "active": False,
            "workers": {},
            "uncertain_radar": dict(offline.uncertain_radar) if offline is not None else {},
        })
    return JSONResponse({
        "active": True,
        "workers": manager.status_summary(),
        "uncertain_radar": manager.uncertain_radar,
    })


async def get_uncertain_radar(request: Request) -> JSONResponse:
    """Get latest findings from the uncertain observation radar."""
    manager: SessionRealtimeManager | None = getattr(request.app.state, "realtime_manager", None)
    if manager is None:
        offline: SessionRealtimeManager | None = getattr(request.app.state, "offline_radar_manager", None)
        if request.query_params.get("scan") == "1" or request.query_params.get("refresh") == "1":
            pid = request.query_params.get("profile_id")
            offline = _offline_radar_manager(request, pid)
            offline.refresh_uncertain_radar(pid)
        return JSONResponse({
            "active": False,
            "mode": "manual",
            "radar": dict(offline.uncertain_radar) if offline is not None else {},
        })
    if request.query_params.get("scan") == "1" or request.query_params.get("refresh") == "1" or not manager.uncertain_radar:
        pid = request.query_params.get("profile_id")
        manager.refresh_uncertain_radar(pid)
    auto_interval = float(manager._environ.get("MBI_UNCERTAIN_REVIEW_INTERVAL_SECONDS", "0"))
    return JSONResponse({
        "active": True,
        "mode": "periodic" if auto_interval > 0 else "manual",
        "radar": manager.uncertain_radar,
    })


async def trigger_uncertain_radar_scan(request: Request) -> JSONResponse:
    """Trigger manual on-demand scan of uncertain observations for a profile."""
    try:
        body = await request.json() if request.method == "POST" else {}
    except Exception:
        body = {}
    pid = body.get("profile_id") or request.query_params.get("profile_id")
    manager: SessionRealtimeManager | None = getattr(request.app.state, "realtime_manager", None)
    if manager is None:
        scanner = _offline_radar_manager(request, pid)
        scanner.refresh_uncertain_radar(pid)
        return JSONResponse({
            "status": "success",
            "mode": "manual",
            "profile_id": pid or "all",
            "radar": dict(scanner.uncertain_radar),
        })
    manager.refresh_uncertain_radar(pid)
    return JSONResponse({
        "status": "success",
        "mode": "manual",
        "profile_id": pid or "all",
        "radar": manager.uncertain_radar,
    })


def _prune_stale_files(directory: Path, max_age_days: int) -> int:
    """Remove regular files older than max_age_days inside directory."""
    if max_age_days <= 0 or not directory.is_dir():
        return 0
    cutoff = time.time() - (max_age_days * 86400)
    removed = 0
    for entry in directory.iterdir():
        if not entry.is_file():
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                entry.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def _run_startup_storage_maintenance() -> None:
    from api.plugin_store import prune_plugin_artifacts

    root = Path(os.environ.get("MBI_LOCAL_ROOT", str(_PROJECT_ROOT)))
    admin_dir = root / "data" / "admin"
    temp_days = int(os.environ.get("MBI_TEMP_RETENTION_DAYS", "14"))
    art_days = int(os.environ.get("MBI_PLUGIN_ARTIFACT_RETENTION_DAYS", "30"))
    _prune_stale_files(admin_dir / "report-images", temp_days)
    prune_plugin_artifacts(max_age_days=art_days)


def _should_run_plugin_startup_check() -> bool:
    raw = os.environ.get("MBI_PLUGIN_STARTUP_CHECK")
    if raw is not None:
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return not bool(os.environ.get("PYTEST_CURRENT_TEST"))


@asynccontextmanager
async def lifespan(app: Starlette):
    init_auth_db()
    from api.plugin_store import init_plugin_db
    init_plugin_db()
    manager = None
    plugin_manager = PluginLifecycleManager()
    cleanup_task: asyncio.Task[Any] | None = None
    app.state.realtime_manager = None
    app.state.plugin_manager = plugin_manager
    console_lock = None
    if is_local_bundle(os.environ):
        from filelock import FileLock, Timeout

        lock_path = Path(os.environ.get("MBI_LOCAL_ROOT", str(_PROJECT_ROOT))) / "data/admin/.console.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        console_lock = FileLock(lock_path, timeout=0)
        try:
            console_lock.acquire()
        except Timeout:
            print(
                f"\n[ERROR] An active MBI Console instance is already running (locked: {lock_path}).\n",
                file=sys.stderr,
            )
            raise RuntimeError(f"MBI Console is already running (locked by {lock_path})") from None
    try:
        if os.environ.get("MBI_SESSION_REALTIME") == "1":
            profiles_str = os.environ.get("MBI_REALTIME_PROFILES", "mti")
            profile_ids = [p.strip() for p in profiles_str.split(",") if p.strip()]
            config_root = Path(os.environ.get("MBI_CONFIG_ROOT", "config/profiles"))
            manager = SessionRealtimeManager(profile_ids, os.environ, config_root=config_root)
            app.state.realtime_manager = manager
            await manager.start()
        if _should_run_plugin_startup_check():
            plugin_manager.start_in_background()
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            cleanup_task = asyncio.create_task(asyncio.to_thread(_run_startup_storage_maintenance))
        yield
    finally:
        try:
            if cleanup_task is not None and not cleanup_task.done():
                cleanup_task.cancel()
            await plugin_manager.shutdown()
            if manager is not None:
                await manager.stop()
            from api.job_store import shutdown_job_runner
            await shutdown_job_runner()
        finally:
            if console_lock is not None:
                console_lock.release()


async def health_check(request: Request) -> JSONResponse:
    """Basic health check endpoint."""
    return JSONResponse({"status": "ok", "service": "mbi-admin-api"})


async def robots_txt(request: Request) -> Response:
    """Disallow all web crawlers from indexing the admin console."""
    return PlainTextResponse("User-agent: *\nDisallow: /\n", media_type="text/plain")


async def sitemap_xml(request: Request) -> Response:
    """Admin console has no public sitemap."""
    return PlainTextResponse("Not Found", status_code=404)


async def serve_spa_index(request: Request) -> Response:
    """Serve the Single Page Application index.html or fallback."""
    path = request.url.path
    if path.startswith("/api"):
        return JSONResponse({"error": "Not Found"}, status_code=404)

    # Check if a static file exists directly in dist (e.g. /vite.svg, /favicon.ico)
    if _FRONTEND_DIST.is_dir():
        rel_path = path.lstrip("/")
        target_file = (_FRONTEND_DIST / rel_path).resolve()
        if target_file.is_file() and str(target_file).startswith(str(_FRONTEND_DIST.resolve())):
            return FileResponse(target_file)

    # Missing static resources with file extensions return 404 instead of falling back to SPA HTML
    last_segment = path.rsplit("/", 1)[-1]
    if "." in last_segment:
        return PlainTextResponse("Not Found", status_code=404)

    index_file = _FRONTEND_DIST / "index.html"
    if index_file.is_file():
        return HTMLResponse(index_file.read_text(encoding="utf-8"))
    return HTMLResponse(
        """<!doctype html>
        <html>
          <head><title>MBI Admin Console</title></head>
          <body style="font-family: sans-serif; text-align: center; padding: 50px;">
            <h2>MBI Admin API is running</h2>
            <p>Frontend static assets are not yet compiled into <code>ui/frontend/dist</code>.</p>
            <p>API endpoints are live at <code>/api/*</code>.</p>
          </body>
        </html>
        """
    )


routes: list[BaseRoute] = [
    # Health check & Crawlers
    Route("/health", health_check, methods=["GET"]),
    Route("/robots.txt", robots_txt, methods=["GET"]),
    Route("/sitemap.xml", sitemap_xml, methods=["GET"]),
    Route("/api/realtime/status", get_realtime_status, methods=["GET"]),
    Route("/api/realtime/uncertain-radar", get_uncertain_radar, methods=["GET"]),
    Route("/api/realtime/uncertain-radar/scan", trigger_uncertain_radar_scan, methods=["POST"]),
    # Authentication & User Management
    Route("/api/auth/login", auth_login, methods=["POST"]),
    Route("/api/auth/logout", auth_logout, methods=["POST"]),
    Route("/api/auth/me", auth_me, methods=["GET"]),
    Route("/api/auth/change-password", auth_change_password, methods=["POST"]),
    Route("/api/auth/users", auth_list_users, methods=["GET"]),
    Route("/api/auth/users", auth_create_user, methods=["POST"]),
    Route("/api/auth/users/{user_id:int}/role", auth_update_user_role, methods=["PUT"]),
    Route("/api/auth/users/{user_id:int}/status", auth_update_user_status, methods=["PUT"]),
    Route("/api/auth/users/{user_id:int}/reset-password", auth_admin_reset_password, methods=["POST"]),
    Route("/api/auth/users/{user_id:int}", auth_delete_user, methods=["DELETE"]),
    Route("/api/auth/users/{user_id:int}/api-keys", auth_list_user_api_keys, methods=["GET"]),
    Route("/api/auth/users/{user_id:int}/api-keys", auth_create_user_api_key, methods=["POST"]),
    Route("/api/auth/api-keys", auth_create_api_key, methods=["POST"]),
    Route("/api/auth/api-keys/{key:str}", auth_revoke_api_key, methods=["DELETE"]),
    # Platform Overview / Telemetry
    Route("/api/telemetry", get_telemetry, methods=["GET"]),
    # Profiles Management
    Route("/api/profiles", list_profiles, methods=["GET"]),
    Route("/api/profiles", create_profile, methods=["POST"]),
    Route("/api/profiles/{profile_id}", get_profile_by_id, methods=["GET"]),
    Route("/api/profiles/{profile_id}", update_profile, methods=["PUT"]),
    Route("/api/profiles/{profile_id}/delete-preflight", profile_delete_preflight, methods=["GET"]),
    Route("/api/profiles/{profile_id}", remove_profile, methods=["DELETE"]),
    # Nested Profile Control Plane
    Route("/api/profiles/{profile_id}/status", get_profile_status, methods=["GET"]),
    Route("/api/profiles/{profile_id}/config", get_profile_config, methods=["GET"]),
    Route("/api/profiles/{profile_id}/config", update_profile_config, methods=["PUT"]),
    Route("/api/profiles/{profile_id}/prompts", get_profile_prompts, methods=["GET"]),
    Route("/api/profiles/{profile_id}/prompts", update_profile_prompts, methods=["PUT"]),
    Route("/api/profiles/{profile_id}/rules", get_rules_data, methods=["GET"]),
    Route("/api/profiles/{profile_id}/rules/raw", get_raw_rules, methods=["GET"]),
    Route("/api/profiles/{profile_id}/rules/raw", save_raw_rules, methods=["PUT"]),
    Route("/api/profiles/{profile_id}/rules/entry", add_rule_entry, methods=["POST"]),
    Route("/api/profiles/{profile_id}/rules/entry/{rule_id}", update_rule_entry, methods=["PUT"]),
    Route("/api/profiles/{profile_id}/rules/entry/{rule_id}", delete_rule_entry, methods=["DELETE"]),
    Route("/api/profiles/{profile_id}/rules/toggle", toggle_rule_entry, methods=["POST"]),
    Route("/api/profiles/{profile_id}/rules/catalog", add_catalog_entry, methods=["POST"]),
    Route("/api/profiles/{profile_id}/rules/catalog", update_catalog_entry, methods=["PUT"]),
    Route("/api/profiles/{profile_id}/rules/catalog/{catalog_name}", update_catalog_entry, methods=["PUT"]),
    Route("/api/profiles/{profile_id}/rules/catalog/{catalog_name}", delete_catalog_entry, methods=["DELETE"]),
    Route("/api/profiles/{profile_id}/incidents", list_incidents, methods=["GET"]),
    Route("/api/profiles/{profile_id}/incidents/review", incident_workflow, methods=["GET"]),
    Route("/api/profiles/{profile_id}/incidents/review/{message_id}", incident_workflow, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/merge/preview", incident_workflow, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/split/preview", incident_workflow, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/promote", incident_workflow, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/auto-promote", incident_workflow, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/dismiss-legacy", incident_workflow, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/operations", incident_workflow, methods=["GET"]),
    Route("/api/profiles/{profile_id}/incidents/operations/{operation_id}/undo", incident_workflow, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/backup", incident_workflow, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/{incident_id}/read", incident_workflow, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/merge", api_merge_incidents, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/split", api_split_incident, methods=["POST"]),
    Route("/api/profiles/{profile_id}/incidents/{incident_id}", get_incident, methods=["GET"]),
    Route("/api/profiles/{profile_id}/sent-messages", list_sent_messages, methods=["GET"]),
    Route("/api/profiles/{profile_id}/sent-messages/{record_id:int}", get_sent_message_detail, methods=["GET"]),
    Route("/api/profiles/{profile_id}/reports", list_profile_reports, methods=["GET"]),
    Route("/api/profiles/{profile_id}/operations", list_profile_operations, methods=["GET"]),
    Route("/api/profiles/{profile_id}/operations/run", run_profile_operation, methods=["POST"]),
    # Admin Agent Ops
    Route("/api/profiles/{profile_id}/ops/health", get_ops_health, methods=["GET"]),
    Route("/api/profiles/{profile_id}/ops/observations", list_ops_observations, methods=["GET"]),
    Route("/api/profiles/{profile_id}/ops/duplicates", scan_ops_duplicates, methods=["GET"]),
    Route("/api/profiles/{profile_id}/ops/merge", merge_ops_incidents, methods=["POST"]),
    Route("/api/profiles/{profile_id}/ops/batch-merge-duplicates", batch_merge_ops_duplicates, methods=["POST"]),
    Route("/api/profiles/{profile_id}/ops/clean-roundup", clean_ops_roundup, methods=["POST"]),
    Route("/api/profiles/{profile_id}/ops/uncertain", review_ops_uncertain, methods=["GET"]),
    Route("/api/profiles/{profile_id}/ops/promote", promote_ops_observation, methods=["POST"]),
    Route("/api/profiles/{profile_id}/ops/reset-checkpoint", reset_ops_checkpoint, methods=["POST"]),
    Route("/api/profiles/{profile_id}/ops/vacuum", vacuum_ops_database, methods=["POST"]),
    Route("/api/profiles/{profile_id}/ops/morning-digest", publish_ops_morning_digest, methods=["POST"]),
    Route("/api/profiles/{profile_id}/ops/evening-digest", publish_ops_evening_digest, methods=["POST"]),
    Route("/api/profiles/{profile_id}/ops/test-alert", test_ops_alert, methods=["POST"]),
    # Legacy / convenience endpoints for rules
    Route("/api/rules/{profile_id}", get_rules_data, methods=["GET"]),
    Route("/api/rules/{profile_id}/raw", get_raw_rules, methods=["GET"]),
    Route("/api/rules/{profile_id}/raw", save_raw_rules, methods=["PUT"]),
    Route("/api/rules/{profile_id}/entry", add_rule_entry, methods=["POST"]),
    Route("/api/rules/{profile_id}/entry/{rule_id}", update_rule_entry, methods=["PUT"]),
    Route("/api/rules/{profile_id}/entry/{rule_id}", delete_rule_entry, methods=["DELETE"]),
    Route("/api/rules/{profile_id}/toggle", toggle_rule_entry, methods=["POST"]),
    Route("/api/rules/{profile_id}/catalog", add_catalog_entry, methods=["POST"]),
    Route("/api/rules/{profile_id}/catalog", update_catalog_entry, methods=["PUT"]),
    Route("/api/rules/{profile_id}/catalog/{catalog_name}", update_catalog_entry, methods=["PUT"]),
    Route("/api/rules/{profile_id}/catalog/{catalog_name}", delete_catalog_entry, methods=["DELETE"]),
    # Reports
    Route("/api/reports/scrape", scrape_content, methods=["POST"]),
    Route("/api/reports/draft", draft_report, methods=["POST"]),
    Route("/api/reports/render", render_report, methods=["POST"]),
    Route("/api/reports/vt-lookup", vt_lookup_iocs, methods=["POST"]),
    # Legacy config bundle endpoints
    Route("/api/config/files", list_config_files, methods=["GET"]),
    Route("/api/config/file", get_config_file, methods=["GET"]),
    Route("/api/config/file", update_config_file, methods=["PUT"]),
    # Operations & Jobs
    Route("/api/operations/specs", list_specs, methods=["GET"]),
    Route("/api/operations/run", run_operation, methods=["POST"]),
    Route("/api/operations/jobs", list_jobs, methods=["GET"]),
    Route("/api/operations/jobs/{job_id}", get_job, methods=["GET"]),
    # Docs
    Route("/api/docs/list", list_docs, methods=["GET"]),
    Route("/api/docs/file", get_doc_file, methods=["GET"]),
    # External Workflow Plugins Hub
    Route("/api/plugins", list_plugins, methods=["GET"]),
    Route("/api/plugins/invites", list_plugin_invites_route, methods=["GET"]),
    Route("/api/plugins/invites", create_plugin_invites_route, methods=["POST"]),
    Route("/api/plugins/invites/{code}/assign", assign_plugin_invite_route, methods=["PUT"]),
    Route("/api/plugins/invites/{code}", revoke_plugin_invite_route, methods=["DELETE"]),
    Route("/api/plugins/register", register_plugin, methods=["POST"]),
    Route("/api/plugins/register/{registration_id}/claim", claim_plugin, methods=["POST"]),
    Route("/api/plugins/register/{registration_id}/approve", approve_plugin, methods=["POST"]),
    Route("/api/plugins/register/{registration_id}/reject", reject_plugin, methods=["POST"]),
    Route("/api/plugins/self", plugin_self_manifest, methods=["GET", "PUT"]),
    Route("/api/plugins/self/manifest", plugin_self_manifest, methods=["GET", "PUT"]),
    Route("/api/plugins/sdk/version", plugin_sdk_version_route, methods=["GET"]),
    Route("/api/plugins/sdk/bundle", plugin_sdk_bundle_route, methods=["GET"]),
    Route("/api/plugins/notifications", ingest_plugin_notification_route, methods=["POST"]),
    Route("/api/plugins/notifications", list_plugin_notifications_route, methods=["GET"]),
    Route("/api/plugins/notifications/read-all", mark_all_plugin_notifications_read_route, methods=["POST"]),
    Route("/api/plugins/notifications/{notification_id}/read", mark_plugin_notification_read_route, methods=["POST"]),
    Route("/api/plugins/notifications/{notification_id}/download", download_plugin_notification_artifact_route, methods=["GET"]),
    Route("/api/plugins/notifications/{notification_id}/approve-telegram", approve_plugin_notification_telegram_route, methods=["POST"]),
    Route("/api/plugins/notifications/{notification_id}/reject", reject_plugin_notification_route, methods=["POST"]),
    Route("/api/plugins/runs/{run_id}", get_plugin_run_route, methods=["GET"]),
    Route("/api/plugins/runs/{run_id}/callback", plugin_run_callback, methods=["POST"]),
    Route("/api/plugins/runs/{run_id}/download", download_plugin_run_artifact, methods=["GET"]),
    Route("/api/plugins/{plugin_id}", update_plugin_route, methods=["PUT"]),
    Route("/api/plugins/{plugin_id}", delete_plugin_route, methods=["DELETE"]),
    Route("/api/plugins/{plugin_id}/refresh", refresh_plugin_route, methods=["POST"]),
    Route("/api/plugins/{plugin_id}/start", start_local_plugin_route, methods=["POST"]),
    Route("/api/plugins/{plugin_id}/stop", stop_local_plugin_route, methods=["POST"]),
    Route("/api/plugins/{plugin_id}/assignments", plugin_assignments_route, methods=["GET", "PUT"]),
    Route("/api/plugins/{plugin_id}/runs", list_plugin_runs_route, methods=["GET"]),
    Route("/api/plugins/{plugin_id}/actions/{action_id}/run", run_plugin_action, methods=["POST"]),
]

# If frontend dist directory has assets, mount static files
if (_FRONTEND_DIST / "assets").is_dir():
    routes.append(Mount("/assets", StaticFiles(directory=_FRONTEND_DIST / "assets"), name="assets"))

# Catch-all for SPA client-side routing
routes.append(Route("/{full_path:path}", serve_spa_index, methods=["GET"]))

cors_origins = [
    origin.strip()
    for origin in os.environ.get(
        "MBI_CORS_ORIGINS",
        "http://127.0.0.1:8501,http://localhost:8501,http://127.0.0.1:5173,http://localhost:5173",
    ).split(",")
    if origin.strip()
]

middleware = [
    Middleware(SecurityHeadersMiddleware),
    Middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    ),
    Middleware(AuthenticationMiddleware, backend=MbiAuthBackend()),
    Middleware(RBACMiddleware),
]

app = Starlette(debug=False, routes=routes, middleware=middleware, lifespan=lifespan)
