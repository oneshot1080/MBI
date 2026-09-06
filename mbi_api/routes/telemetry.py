"""Telemetry and system health routes for MBI API."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mti_digest.configuration.profiles import get_profile, load_profiles
from ui._lib.config_bundle import resolve_state_dir
from ui._lib.incident_feed import get_source_and_vendor_status
from ui._lib.profiles_manager import get_profile_metrics

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


async def get_telemetry(request: Request) -> JSONResponse:
    """Get system telemetry, optionally scoped to a profile."""
    profile_id = request.query_params.get("profile_id")
    profiles = load_profiles()

    selected_profile = None
    if profile_id:
        selected_profile = get_profile(profile_id)
    if not selected_profile and profiles:
        selected_profile = profiles[0]

    profile_metrics: dict[str, Any] = {}
    if selected_profile:
        profile_metrics = get_profile_metrics(selected_profile, root_dir=_PROJECT_ROOT)

    source_vendor = get_source_and_vendor_status(
        config_root=_PROJECT_ROOT / "config",
        profile_id=selected_profile.id if selected_profile else "mti",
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
                    "status": p.status,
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
                    "status": p.status,
                }
            )

    response_data = {
        "active_profile": selected_profile.id if selected_profile else "mti",
        "profile_metrics": profile_metrics,
        "source_status": source_vendor.get("source_channel_status", "unknown"),
        "vendor_status": source_vendor.get("vendor_service_status", "unknown"),
        "database_status": source_vendor.get("database_status", "unknown"),
        "total_incidents": source_vendor.get("total_incidents", 0),
        "profiles_summary": all_profiles_summary,
    }

    return JSONResponse(response_data)
