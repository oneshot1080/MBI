"""Main Starlette ASGI application for MBI Admin API."""

from __future__ import annotations

from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles

from mbi_api.routes.config import (
    get_config_file,
    get_profile_config,
    get_profile_prompts,
    list_config_files,
    update_config_file,
    update_profile_config,
    update_profile_prompts,
)
from mbi_api.routes.docs import get_doc_file, list_docs
from mbi_api.routes.incidents import list_incidents
from mbi_api.routes.operations import (
    get_job,
    list_jobs,
    list_profile_operations,
    list_specs,
    run_operation,
    run_profile_operation,
)
from mbi_api.routes.profiles import (
    create_profile,
    get_profile_by_id,
    get_profile_status,
    list_profiles,
    profile_delete_preflight,
    remove_profile,
    update_profile,
)
from mbi_api.routes.reports import (
    draft_report,
    list_profile_reports,
    render_report,
    scrape_content,
)
from mbi_api.routes.rules import (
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
from mbi_api.routes.telemetry import get_telemetry

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_FRONTEND_DIST = _PROJECT_ROOT / "ui" / "frontend" / "dist"


async def health_check(request: Request) -> JSONResponse:
    """Basic health check endpoint."""
    return JSONResponse({"status": "ok", "service": "mbi-admin-api"})


async def serve_spa_index(request: Request) -> Response:
    """Serve the Single Page Application index.html or fallback."""
    if request.url.path.startswith("/api"):
        return JSONResponse({"error": "Not Found"}, status_code=404)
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
    # Health check
    Route("/health", health_check, methods=["GET"]),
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
    Route("/api/profiles/{profile_id}/reports", list_profile_reports, methods=["GET"]),
    Route("/api/profiles/{profile_id}/operations", list_profile_operations, methods=["GET"]),
    Route("/api/profiles/{profile_id}/operations/run", run_profile_operation, methods=["POST"]),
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
]

# If frontend dist directory has assets, mount static files
if (_FRONTEND_DIST / "assets").is_dir():
    routes.append(Mount("/assets", StaticFiles(directory=_FRONTEND_DIST / "assets"), name="assets"))

# Catch-all for SPA client-side routing
routes.append(Route("/{full_path:path}", serve_spa_index, methods=["GET"]))

middleware = [
    Middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )
]

app = Starlette(debug=False, routes=routes, middleware=middleware)
