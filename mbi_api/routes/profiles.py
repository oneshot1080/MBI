"""Profile management routes for MBI API."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi.configuration.discovery import discover_profiles, load_profile
from mbi.errors import ConfigError
from mbi_api.profile_transactions import (
    ConfigTransactionError,
    ProfileConfigTransaction,
    profile_unit_names,
)
from ui._lib.profiles_manager import get_profile_metrics

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PROFILES_DIR = _PROJECT_ROOT / "config" / "profiles"

def _profile_runtime_state(profile_id: str) -> str:
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return "unknown"
    for unit in profile_unit_names(profile_id):
        try:
            result = subprocess.run(
                [systemctl, "is-active", unit],
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError:
            return "unknown"
        if result.returncode == 0:
            return "active"
    return "inactive"


def _profile_state_fields(profile: Any) -> dict[str, str]:
    config_state = "enabled" if profile.enabled else "disabled"
    runtime_state = _profile_runtime_state(profile.id)
    if runtime_state == "unknown":
        deployment_state = "unknown"
    else:
        deployment_state = (
            "applied" if profile.enabled == (runtime_state == "active") else "pending"
        )
    return {
        "config_state": config_state,
        "runtime_state": runtime_state,
        "deployment_state": deployment_state,
    }


def _profile_payload(
    profile: Any,
    *,
    commit: str | None = None,
    bundle_hash: str | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": profile.id,
        "name": profile.name,
        "domain": profile.domain,
        "description": profile.description,
        "enabled": profile.enabled,
        "config_version": profile.config_version,
        "status": "active" if profile.enabled else "disabled",
        **_profile_state_fields(profile),
    }
    try:
        item["metrics"] = get_profile_metrics(profile, root_dir=_PROJECT_ROOT)
    except Exception:
        item["metrics"] = {}
    if commit is not None:
        item["commit"] = commit
    if bundle_hash is not None:
        item["bundle_hash"] = bundle_hash
    return item


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _profile_manifest(
    *,
    profile_id: str,
    name: str,
    domain: str,
    description: str,
    enabled: bool,
    config_version: int,
) -> str:
    return (
        "[profile]\n"
        f"id = {_toml_string(profile_id)}\n"
        f"name = {_toml_string(name)}\n"
        f"domain = {_toml_string(domain)}\n"
        f"description = {_toml_string(description)}\n"
        f"enabled = {str(enabled).lower()}\n"
        f"config_version = {config_version}\n"
    )


async def list_profiles(request: Request) -> JSONResponse:
    """List all configured channel profiles with their metadata and runtime status."""
    try:
        profiles = discover_profiles(_PROFILES_DIR)
    except Exception as exc:
        return JSONResponse({"profiles": [], "error": str(exc)})

    data = []
    for p in profiles:
        data.append(_profile_payload(p))
    return JSONResponse({"profiles": data})


async def get_profile_by_id(request: Request) -> JSONResponse:
    """Get detailed profile info including runtime metrics."""
    profile_id = request.path_params["profile_id"]
    try:
        p = load_profile(_PROFILES_DIR, profile_id)
    except ConfigError:
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)

    return JSONResponse({"profile": _profile_payload(p)})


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
        **_profile_state_fields(p),
        "metrics": metrics,
    })


async def create_profile(request: Request) -> JSONResponse:
    """Create a new profile bundle from template, validate and commit without activation."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    raw_profile_id = body.get("id", "")
    if not isinstance(raw_profile_id, str):
        return JSONResponse({"error": "Profile ID must be a string"}, status_code=400)
    profile_id = raw_profile_id.strip().lower()
    if not profile_id:
        return JSONResponse({"error": "Profile ID is required"}, status_code=400)

    name = body.get("name", profile_id.upper())
    domain = body.get("domain", "General Threat Intelligence")
    description = body.get("description", "")
    if not all(isinstance(value, str) for value in (name, domain, description)):
        return JSONResponse({"error": "name, domain and description must be strings"}, status_code=400)
    enabled = body.get("enabled", False)
    if not isinstance(enabled, bool):
        return JSONResponse({"error": "enabled must be a boolean"}, status_code=400)
    actor = body.get("actor", "admin")
    custom_files = body.get("custom_files")

    tx = ProfileConfigTransaction(_PROJECT_ROOT)
    try:
        commit_hash, bundle_hash = tx.create_profile(
            profile_id=profile_id,
            name=name,
            domain=domain,
            description=description,
            enabled=enabled,
            actor=actor,
            custom_files=custom_files,
        )
        profile = load_profile(_PROFILES_DIR, profile_id)
        return JSONResponse(
            {"profile": _profile_payload(profile, commit=commit_hash, bundle_hash=bundle_hash)},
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
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    allowed = {"name", "domain", "description", "enabled", "actor"}
    unknown = sorted(set(body) - allowed)
    if unknown:
        return JSONResponse(
            {"error": f"Unsupported profile fields: {', '.join(unknown)}"}, status_code=400
        )
    if not any(field in body for field in ("name", "domain", "description", "enabled")):
        return JSONResponse({"error": "No profile fields provided"}, status_code=400)

    current = load_profile(_PROFILES_DIR, profile_id)
    enabled = body.get("enabled", current.enabled)
    if not isinstance(enabled, bool):
        return JSONResponse({"error": "enabled must be a boolean"}, status_code=400)
    metadata = {
        field: body[field]
        for field in ("name", "domain", "description")
        if field in body
    }
    if not all(isinstance(value, str) for value in metadata.values()):
        return JSONResponse({"error": "name, domain and description must be strings"}, status_code=400)
    changes = {
        "profile.toml": _profile_manifest(
            profile_id=current.id,
            name=metadata.get("name", current.name),
            domain=metadata.get("domain", current.domain),
            description=metadata.get("description", current.description),
            enabled=enabled,
            config_version=current.config_version,
        )
    }
    actor = body.get("actor", "admin")

    tx = ProfileConfigTransaction(_PROJECT_ROOT)
    try:
        commit_hash, bundle_hash = tx.commit(profile_id, changes, actor=actor)
        profile = load_profile(_PROFILES_DIR, profile_id)
        return JSONResponse(
            {"profile": _profile_payload(profile, commit=commit_hash, bundle_hash=bundle_hash)}
        )
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to update profile: {exc}"}, status_code=500)


async def remove_profile(request: Request) -> JSONResponse:
    """Safely remove profile after verifying confirmation and inactive state."""
    profile_id = request.path_params["profile_id"]

    # Check confirmation in body or query param
    confirmed = False
    body: dict[str, Any] = {}
    try:
        parsed_body = await request.json()
        if isinstance(parsed_body, dict):
            body = parsed_body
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
    actor = body.get("actor", actor)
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
