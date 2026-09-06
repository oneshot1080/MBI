"""Security rules management routes for MBI API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mti_digest.configuration.profiles import (
    get_profile,
    resolve_profile_ruleset_path,
)
from ui._lib.rules_manager import (
    RuleValidationError,
    add_rule,
    delete_rule,
    get_catalogs,
    get_priorities,
    get_rule_by_id,
    get_rules,
    load_rules_doc,
    serialize_rules,
    toggle_rule,
    update_rule,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _get_rules_file(profile_id: str) -> Path:
    profile = get_profile(profile_id)
    if profile:
        return resolve_profile_ruleset_path(profile)
    return _PROJECT_ROOT / "config" / "profiles" / profile_id / "rules.toml"


async def get_rules_data(request: Request) -> JSONResponse:
    """Get parsed rules, catalogs, and priorities for a profile."""
    profile_id = request.path_params["profile_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse(
            {"error": f"Rules file for profile '{profile_id}' not found at {rules_file}"},
            status_code=404,
        )

    try:
        content = rules_file.read_text(encoding="utf-8")
        data = load_rules_doc(content)
        return JSONResponse(
            {
                "profile_id": profile_id,
                "file_path": str(rules_file),
                "rules": get_rules(data),
                "catalogs": get_catalogs(data),
                "priorities": get_priorities(data),
            }
        )
    except Exception as exc:
        return JSONResponse({"error": f"Failed to load rules: {exc}"}, status_code=500)


async def get_raw_rules(request: Request) -> JSONResponse:
    """Get raw TOML content of ruleset."""
    profile_id = request.path_params["profile_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": f"Rules file not found"}, status_code=404)

    content = rules_file.read_text(encoding="utf-8")
    return JSONResponse({"profile_id": profile_id, "raw_content": content})


async def save_raw_rules(request: Request) -> JSONResponse:
    """Save raw TOML content of ruleset after syntax validation."""
    profile_id = request.path_params["profile_id"]
    rules_file = _get_rules_file(profile_id)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    raw_content = body.get("raw_content")
    if raw_content is None:
        return JSONResponse({"error": "Missing 'raw_content'"}, status_code=400)

    try:
        load_rules_doc(raw_content)  # Validate syntax
    except Exception as exc:
        return JSONResponse({"error": f"Invalid TOML content: {exc}"}, status_code=400)

    rules_file.parent.mkdir(parents=True, exist_ok=True)
    rules_file.write_text(raw_content, encoding="utf-8")
    return JSONResponse({"message": "Rules updated successfully"})


async def add_rule_entry(request: Request) -> JSONResponse:
    """Add a new rule to the ruleset."""
    profile_id = request.path_params["profile_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": "Rules file not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    rule_id = body.get("id")
    priority = body.get("priority", "medium")
    description = body.get("description", "")
    enabled = body.get("enabled", True)
    criteria = body.get("criteria", {})

    if not rule_id or not description:
        return JSONResponse({"error": "'id' and 'description' are required"}, status_code=400)

    try:
        content = rules_file.read_text(encoding="utf-8")
        data = load_rules_doc(content)
        new_data = add_rule(
            data,
            rule_id=rule_id,
            priority=priority,
            description=description,
            enabled=enabled,
            criteria=criteria,
        )
        rules_file.write_text(serialize_rules(new_data), encoding="utf-8")
        return JSONResponse({"message": f"Rule '{rule_id}' added successfully"}, status_code=201)
    except RuleValidationError as val_err:
        return JSONResponse({"error": str(val_err)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to add rule: {exc}"}, status_code=500)


async def update_rule_entry(request: Request) -> JSONResponse:
    """Update an existing rule."""
    profile_id = request.path_params["profile_id"]
    rule_id = request.path_params["rule_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": "Rules file not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    try:
        content = rules_file.read_text(encoding="utf-8")
        data = load_rules_doc(content)
        new_data = update_rule(
            data,
            rule_id=rule_id,
            new_rule_id=body.get("new_id"),
            priority=body.get("priority"),
            description=body.get("description"),
            enabled=body.get("enabled"),
            criteria=body.get("criteria"),
        )
        rules_file.write_text(serialize_rules(new_data), encoding="utf-8")
        return JSONResponse({"message": f"Rule '{rule_id}' updated successfully"})
    except RuleValidationError as val_err:
        return JSONResponse({"error": str(val_err)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to update rule: {exc}"}, status_code=500)


async def toggle_rule_entry(request: Request) -> JSONResponse:
    """Toggle a rule's enabled status."""
    profile_id = request.path_params["profile_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": "Rules file not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    rule_id = body.get("rule_id")
    enabled = body.get("enabled")
    if rule_id is None or enabled is None:
        return JSONResponse({"error": "'rule_id' and 'enabled' are required"}, status_code=400)

    try:
        content = rules_file.read_text(encoding="utf-8")
        data = load_rules_doc(content)
        new_data = toggle_rule(data, rule_id, bool(enabled))
        rules_file.write_text(serialize_rules(new_data), encoding="utf-8")
        return JSONResponse({"message": f"Rule '{rule_id}' toggled to {enabled}"})
    except RuleValidationError as val_err:
        return JSONResponse({"error": str(val_err)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to toggle rule: {exc}"}, status_code=500)


async def delete_rule_entry(request: Request) -> JSONResponse:
    """Delete a rule entry."""
    profile_id = request.path_params["profile_id"]
    rule_id = request.path_params["rule_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": "Rules file not found"}, status_code=404)

    try:
        content = rules_file.read_text(encoding="utf-8")
        data = load_rules_doc(content)
        new_data = delete_rule(data, rule_id)
        rules_file.write_text(serialize_rules(new_data), encoding="utf-8")
        return JSONResponse({"message": f"Rule '{rule_id}' deleted successfully"})
    except RuleValidationError as val_err:
        return JSONResponse({"error": str(val_err)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to delete rule: {exc}"}, status_code=500)
