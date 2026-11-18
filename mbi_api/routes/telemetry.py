"""Telemetry and system health routes for MBI API."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi.adapters.state.profile_paths import resolve_profile_database, resolve_state_dir
from mbi.configuration.discovery import discover_profiles, load_profile
from ui._lib.incident_feed import get_source_and_vendor_status
from ui._lib.profiles_manager import get_profile_metrics
from ui._lib.reports_manager import load_run_records

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PROFILES_DIR = _PROJECT_ROOT / "config" / "profiles"


async def get_telemetry(request: Request) -> JSONResponse:
    """Get platform overview telemetry aggregating all profiles, or focus on one."""
    profile_id = request.query_params.get("profile_id")
    try:
        profiles = discover_profiles(_PROFILES_DIR)
    except Exception:
        profiles = ()

    selected_profile = None
    if profile_id:
        try:
            selected_profile = load_profile(_PROFILES_DIR, profile_id)
        except Exception:
            pass

    if not selected_profile and profiles:
        selected_profile = profiles[0]

    profile_metrics: dict[str, Any] = {}
    if selected_profile:
        profile_metrics = get_profile_metrics(selected_profile, root_dir=_PROJECT_ROOT)

    active_id = selected_profile.id if selected_profile else (profile_id or "")

    last_run: dict[str, Any] | None = None
    if active_id:
        try:
            records = load_run_records(active_id, limit=1)
            if records:
                record = records[0]
                last_run = {
                    "run_id": record.run_id,
                    "status": record.status,
                    "started_at": record.started_at,
                    "completed_at": record.completed_at,
                    "chunk_count": record.raw_payload.get("chunk_count", 0),
                    "telemetry": record.raw_payload.get("telemetry", {}),
                }
        except Exception:
            last_run = None

    source_vendor = get_source_and_vendor_status(
        config_root=_PROJECT_ROOT / "config",
        profile_id=active_id,
    )

    all_profiles_summary = []
    for p in profiles:
        try:
            m = get_profile_metrics(p, root_dir=_PROJECT_ROOT)
            all_profiles_summary.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "domain": p.domain,
                    "status": "active" if p.enabled else "disabled",
                    "checkpoint": m.get("checkpoint", "Chưa có"),
                    "checkpoint_time": m.get("checkpoint_time", "None"),
                    "rules_count": m.get("rules_count", 0),
                    "enabled_rules": m.get("enabled_rules", 0),
                }
            )
        except Exception:
            all_profiles_summary.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "domain": p.domain,
                    "status": "active" if p.enabled else "disabled",
                    "checkpoint": "Chưa có",
                    "checkpoint_time": "None",
                    "rules_count": 0,
                    "enabled_rules": 0,
                }
            )

    # Real inspection of SQLite DB, Source channel, and Analyzer status
    target_db = resolve_profile_database(active_id)
    if target_db and target_db.is_file():
        try:
            import sqlite3
            with sqlite3.connect(f"file:{target_db.as_posix()}?mode=ro", uri=True) as conn:
                conn.execute("SELECT 1").fetchone()
            database_status = "Sẵn sàng"
        except Exception:
            database_status = "Lỗi kết nối"
    else:
        database_status = "Chưa kết nối"

    source_chan = source_vendor.get("source_channel", "")
    if source_chan and source_chan != "Not configured":
        source_status = "OK"
    else:
        source_status = "Chưa cấu hình"

    analyzer_vendor = source_vendor.get("analyzer_vendor", "codex")
    analyzer_model = source_vendor.get("analyzer_model", "")
    vendor_status = f"{analyzer_vendor} ({analyzer_model})" if analyzer_model else analyzer_vendor

    return JSONResponse(
        {
            "active_profile": active_id,
            "profile_metrics": profile_metrics,
            "profiles_summary": all_profiles_summary,
            "source_and_vendor": source_vendor,
            "total_incidents": source_vendor["total_incidents"],
            "database_status": database_status,
            "source_status": source_status,
            "vendor_status": vendor_status,
            "last_run": last_run,
        }
    )
