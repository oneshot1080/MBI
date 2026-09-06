"""Profile management routes for MBI API."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi.configuration.discovery import discover_profiles, load_profile
from mbi.errors import ConfigError
from mbi_api.profile_transactions import (
    ConfigTransactionError,
    ProfileConfigTransaction,
)
from ui._lib.profiles_manager import get_profile_metrics

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PROFILES_DIR = _PROJECT_ROOT / "config" / "profiles"


async def list_profiles(request: Request) -> JSONResponse:
    """List all configured channel profiles with their metadata and runtime status."""
    try:
        profiles = discover_profiles(_PROFILES_DIR)
    except Exception as exc:
        return JSONResponse({"profiles": [], "error": str(exc)})

    data = []
    for p in profiles:
        item = {
            "id": p.id,
            "name": p.name,
            "domain": p.domain,
            "description": p.description,
            "enabled": p.enabled,
            "config_version": p.config_version,
            "status": "active" if p.enabled else "disabled",
        }
        try:
            item["metrics"] = get_profile_metrics(p, root_dir=_PROJECT_ROOT)
        except Exception:
            item["metrics"] = {}
        data.append(item)
    return JSONResponse({"profiles": data})


async def get_profile_by_id(request: Request) -> JSONResponse:
    """Get detailed profile info including runtime metrics."""
    profile_id = request.path_params["profile_id"]
    try:
        p = load_profile(_PROFILES_DIR, profile_id)
    except ConfigError:
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)

    item = {
        "id": p.id,
        "name": p.name,
        "domain": p.domain,
        "description": p.description,
        "enabled": p.enabled,
        "config_version": p.config_version,
        "status": "active" if p.enabled else "disabled",
    }
    try:
        item["metrics"] = get_profile_metrics(p, root_dir=_PROJECT_ROOT)
    except Exception:
        item["metrics"] = {}
    return JSONResponse({"profile": item})


async def get_profile_status(request: Request) -> JSONResponse:
    """Get telemetry and status specifically for one profile."""
    profile_id = request.path_params["profile_id"]
    try:
        p = load_profile(_PROFILES_DIR, profile_id)
    except ConfigError:
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)

    metrics = get_profile_metrics(p, root_dir=_PROJECT_ROOT)
    return JSONResponse({
        "profile_id": p.id,
        "name": p.name,
        "status": "active" if p.enabled else "disabled",
        "metrics": metrics,
    })


async def create_profile(request: Request) -> JSONResponse:
    """Create a new profile bundle from template, validate and commit without activation."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)

    profile_id = body.get("id", "").strip().lower()
    if not profile_id:
        return JSONResponse({"error": "Profile ID is required"}, status_code=400)

    name = body.get("name", profile_id.upper())
    domain = body.get("domain", "General Threat Intelligence")
    description = body.get("description", "")
    actor = body.get("actor", "admin")
    custom_files = body.get("custom_files")

    tx = ProfileConfigTransaction(_PROJECT_ROOT)
    try:
        commit_hash, bundle_hash = tx.create_profile(
            profile_id=profile_id,
            name=name,
            domain=domain,
            description=description,
            actor=actor,
            custom_files=custom_files,
        )
        return JSONResponse(
            {
                "profile": {
                    "id": profile_id,
                    "name": name,
                    "domain": domain,
                    "description": description,
                    "enabled": True,
                    "config_version": 1,
                    "commit": commit_hash,
                    "bundle_hash": bundle_hash,
                }
            },
            status_code=201,
        )
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to create profile: {exc}"}, status_code=500)


async def update_profile(request: Request) -> JSONResponse:
    """Update profile metadata or manifest."""
    profile_id = request.path_params["profile_id"]
    try:
        load_profile(_PROFILES_DIR, profile_id)
    except ConfigError:
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)

    actor = body.get("actor", "admin")
    changes = {}
    if "files" in body and isinstance(body["files"], dict):
        changes.update(body["files"])
    elif "manifest" in body:
        changes["profile.toml"] = body["manifest"]

    if not changes:
        return JSONResponse({"error": "No valid changes provided in payload"}, status_code=400)

    tx = ProfileConfigTransaction(_PROJECT_ROOT)
    try:
        commit_hash, bundle_hash = tx.commit(profile_id, changes, actor=actor)
        return JSONResponse({
            "profile_id": profile_id,
            "commit": commit_hash,
            "bundle_hash": bundle_hash,
            "message": "Profile updated successfully",
        })
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to update profile: {exc}"}, status_code=500)


async def remove_profile(request: Request) -> JSONResponse:
    """Safely remove profile after verifying confirmation and inactive state."""
    profile_id = request.path_params["profile_id"]

    # Check confirmation in body or query param
    confirmed = False
    try:
        body = await request.json()
        if isinstance(body, dict):
            confirmed = bool(body.get("confirmed", False))
    except Exception:
        pass

    if not confirmed:
        confirmed = request.query_params.get("confirmed", "").lower() in ("true", "1", "yes")

    if not confirmed:
        return JSONResponse(
            {"error": f"Confirmation is required to delete profile '{profile_id}'."},
            status_code=400,
        )

    actor = request.query_params.get("actor", "admin")
    tx = ProfileConfigTransaction(_PROJECT_ROOT)
    try:
        commit_hash = tx.delete_profile(profile_id, actor=actor, confirmed=True)
        return JSONResponse({
            "message": f"Profile '{profile_id}' deleted successfully",
            "commit": commit_hash,
        })
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to delete profile: {exc}"}, status_code=500)
