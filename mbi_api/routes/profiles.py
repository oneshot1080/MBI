"""Profile management routes for MBI API."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi.configuration.discovery import discover_profiles, load_profile
from mbi.errors import ConfigError
from mbi_api.profile_transactions import (
    ConfigTransactionError,
    ProfileConfigTransaction,
    create_profile_config_transaction,
    profile_unit_names,
)
from ui._lib.profiles_manager import get_profile_metrics

_PROJECT_ROOT = Path(os.environ.get("MBI_CONFIG_SOURCE", Path(__file__).resolve().parents[2]))
_PROFILES_DIR = _PROJECT_ROOT / "config" / "profiles"

def _profile_runtime_state(profile_id: str) -> str:
    if os.environ.get("MBI_LOCAL_MANUAL_ONLY") == "1":
        return "manual-only"
    systemctl = shutil.which("systemctl")
    if not systemctl:
        if os.environ.get("MBI_SESSION_REALTIME") == "1":
            realtime_profiles = [
                p.strip()
                for p in os.environ.get("MBI_REALTIME_PROFILES", "mti").split(",")
                if p.strip()
            ]
            return "active" if profile_id in realtime_profiles else "inactive"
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
    if runtime_state in {"unknown", "manual-only"}:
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


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        value = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _profile_bundle_summary(profile_id: str) -> dict[str, Any]:
    """Expose safe, non-secret profile bundle fields for the control plane."""
    profile_dir = _PROFILES_DIR / profile_id
    service = _read_toml(profile_dir / "service.toml").get("service", {})
    components = _read_toml(profile_dir / "components.toml").get("components", {})
    providers = _read_toml(profile_dir / "providers.toml").get("providers", {})
    telegram = providers.get("telegram", {})
    from mbi.composition.builtins import resolve_analyzer_metadata

    meta = resolve_analyzer_metadata(components.get("analyzer", "unknown"), providers)
    analyzer_vendor = meta["vendor"]
    analyzer_model = meta["model"]
    runtime = _read_toml(profile_dir / "runtime.toml").get("runtime", {})
    trigger = service.get("trigger", {})
    realtime = service.get("realtime", {})

    return {
        "mode": service.get("mode", "unknown"),
        "timezone": service.get("timezone", "unknown"),
        "active_days": service.get("active_days", []),
        "schedule": {
            "trigger_schedule_type": trigger.get("schedule_type", "unknown"),
            "trigger_interval_minutes": trigger.get("every_minutes"),
            "trigger_active_start": trigger.get("active_start"),
            "trigger_active_end": trigger.get("active_end"),
            "realtime_active_start": realtime.get("active_start"),
            "realtime_active_end": realtime.get("active_end"),
            "overnight_report_at": realtime.get("overnight_report_at"),
            "morning_report_at": realtime.get("morning_report_at"),
            "dispatch_policy": realtime.get("dispatch_policy"),
            "micro_batch_interval_minutes": realtime.get("micro_batch_interval_minutes"),
        },
        "source": {
            "type": components.get("source", "unknown"),
            "channel": telegram.get("source_channel", ""),
        },
        "destination": {
            "type": components.get("publisher", "unknown"),
            "chat": telegram.get("destination_chat", ""),
        },
        "analyzer": {
            "vendor": analyzer_vendor,
            "model": analyzer_model,
        },
        "runtime": {
            "database": runtime.get("database"),
            "work_directory": runtime.get("work_directory"),
            "report_directory": runtime.get("report_directory"),
            "lock_directory": runtime.get("lock_directory"),
        },
        "files": sorted(
            str(path.relative_to(profile_dir)).replace("\\", "/")
            for path in profile_dir.rglob("*")
            if path.is_file() and not path.name.startswith(".")
        )
        if profile_dir.is_dir()
        else [],
    }


def _profile_payload(
    profile: Any,
    *,
    commit: str | None = None,
    bundle_hash: str | None = None,
) -> dict[str, Any]:
    summary = _profile_bundle_summary(profile.id)
    item: dict[str, Any] = {
        "id": profile.id,
        "name": profile.name,
        "domain": profile.domain,
        "description": profile.description,
        "enabled": profile.enabled,
        "config_version": profile.config_version,
        "status": "active" if profile.enabled else "disabled",
        **_profile_state_fields(profile),
        "mode": summary["mode"],
        "timezone": summary["timezone"],
        "active_days": summary["active_days"],
        "schedule": summary["schedule"],
        "source": summary["source"],
        "destination": summary["destination"],
        "analyzer": summary["analyzer"],
        "runtime": summary["runtime"],
        "files": summary["files"],
        "source_channel": summary["source"]["channel"],
        "destination_chat": summary["destination"]["chat"],
        "ruleset_file": "rules.toml",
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

    tx = create_profile_config_transaction(_PROJECT_ROOT)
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

    tx = create_profile_config_transaction(_PROJECT_ROOT)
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


async def profile_delete_preflight(request: Request) -> JSONResponse:
    """Return deletion impact without changing profile or service state."""
    profile_id = request.path_params["profile_id"]
    tx = ProfileConfigTransaction(_PROJECT_ROOT)
    return JSONResponse(tx.delete_preflight(profile_id))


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
