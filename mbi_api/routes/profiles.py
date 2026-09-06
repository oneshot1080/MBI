"""Profile management routes for MBI API."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mti_digest.configuration.profiles import (
    delete_profile,
    get_profile,
    load_profiles,
    upsert_profile,
)
from mti_digest.domain.profile import ChannelProfile
from ui._lib.profiles_manager import get_profile_metrics


async def list_profiles(request: Request) -> JSONResponse:
    """List all configured channel profiles with their basic metadata."""
    profiles = load_profiles()
    data = []
    for p in profiles:
        item = asdict(p)
        try:
            metrics = get_profile_metrics(p)
            item["metrics"] = metrics
        except Exception:
            item["metrics"] = {}
        data.append(item)
    return JSONResponse({"profiles": data})


async def get_profile_by_id(request: Request) -> JSONResponse:
    """Get detailed profile info including runtime metrics."""
    profile_id = request.path_params["profile_id"]
    p = get_profile(profile_id)
    if not p:
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)
    item = asdict(p)
    try:
        item["metrics"] = get_profile_metrics(p)
    except Exception:
        item["metrics"] = {}
    return JSONResponse({"profile": item})


async def create_profile(request: Request) -> JSONResponse:
    """Create a new channel profile."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)

    profile_id = body.get("id", "").strip().lower()
    if not profile_id:
        return JSONResponse({"error": "Profile ID is required"}, status_code=400)

    if not all(c.isalnum() or c in "-_" for c in profile_id):
        return JSONResponse(
            {"error": "Profile ID must contain only alphanumeric characters, dashes, or underscores"},
            status_code=400,
        )

    existing = get_profile(profile_id)
    if existing:
        return JSONResponse({"error": f"Profile '{profile_id}' already exists"}, status_code=409)

    profile_data = {
        "id": profile_id,
        "name": body.get("name", profile_id.upper()),
        "domain": body.get("domain", "General Threat Intelligence"),
        "status": body.get("status", "active"),
        "source_channel": body.get("source_channel", ""),
        "destination_chat": body.get("destination_chat", ""),
        "ruleset_file": body.get("ruleset_file", f"profiles/{profile_id}/rules.toml"),
        "config_file": body.get("config_file", f"profiles/{profile_id}/config.toml"),
        "extract_prompt": body.get("extract_prompt", f"config/profiles/{profile_id}/extract.txt"),
        "synthesize_prompt": body.get("synthesize_prompt", f"config/profiles/{profile_id}/synthesize.txt"),
        "description": body.get("description", ""),
        "source_type": body.get("source_type", "telegram"),
        "analyzer_vendor": body.get("analyzer_vendor", "codex"),
        "analyzer_model": body.get("analyzer_model", "gpt-5.6-luna"),
        "schedule_active_hours": body.get("schedule_active_hours", "08:00-20:00"),
        "schedule_interval_minutes": int(body.get("schedule_interval_minutes", 60)),
    }
    profile = ChannelProfile.from_dict(profile_data)

    try:
        upsert_profile(profile)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to save profile: {exc}"}, status_code=500)

    return JSONResponse({"profile": asdict(profile)}, status_code=201)


async def update_profile(request: Request) -> JSONResponse:
    """Update an existing channel profile."""
    profile_id = request.path_params["profile_id"]
    existing = get_profile(profile_id)
    if not existing:
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)

    merged = asdict(existing)
    merged.update(body)
    merged["id"] = profile_id
    profile = ChannelProfile.from_dict(merged)

    try:
        upsert_profile(profile)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to update profile: {exc}"}, status_code=500)

    return JSONResponse({"profile": asdict(profile)})


async def remove_profile(request: Request) -> JSONResponse:
    """Delete a channel profile."""
    profile_id = request.path_params["profile_id"]
    if profile_id == "mti":
        return JSONResponse({"error": "Cannot delete the default 'mti' profile"}, status_code=400)

    existing = get_profile(profile_id)
    if not existing:
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)

    try:
        delete_profile(profile_id)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to delete profile: {exc}"}, status_code=500)

    return JSONResponse({"message": f"Profile '{profile_id}' deleted successfully"})
