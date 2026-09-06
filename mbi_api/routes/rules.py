"""Security rules management routes for MBI API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi_api.profile_transactions import (
    ConfigTransactionError,
    ProfileConfigTransaction,
)
from ui._lib.rules_manager import (
    RuleValidationError,
    add_rule,
    delete_rule,
    get_catalogs,
    get_priorities,
    get_rules,
    load_rules_doc,
    serialize_rules,
    toggle_rule,
    update_catalog,
    update_rule,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PROFILES_DIR = _PROJECT_ROOT / "config" / "profiles"


def _get_rules_file(profile_id: str) -> Path:
    return _PROFILES_DIR / profile_id / "rules.toml"


def _mutation_response(
    profile_id: str,
    message: str,
    commit_hash: str,
    bundle_hash: str,
    *,
    status_code: int = 200,
    **extra: Any,
) -> JSONResponse:
    return JSONResponse(
        {
            "profile_id": profile_id,
            "message": message,
            "commit": commit_hash,
            "bundle_hash": bundle_hash,
            "deployment_state": "pending",
            **extra,
        },
        status_code=status_code,
    )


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
                "file_path": str(rules_file.relative_to(_PROJECT_ROOT)),
                "rules": get_rules(data),
                "catalogs": get_catalogs(data),
                "priorities": get_priorities(data),
            }
        )
    except Exception as exc:
        return JSONResponse({"error": f"Failed to parse rules: {exc}"}, status_code=500)


async def get_raw_rules(request: Request) -> JSONResponse:
    """Get raw TOML text of rules for a profile."""
    profile_id = request.path_params["profile_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse(
            {"error": f"Rules file for profile '{profile_id}' not found"},
            status_code=404,
        )

    try:
        content = rules_file.read_text(encoding="utf-8")
        return JSONResponse({"profile_id": profile_id, "raw_content": content})
    except Exception as exc:
        return JSONResponse({"error": f"Failed to read rules: {exc}"}, status_code=500)


async def save_raw_rules(request: Request) -> JSONResponse:
    """Save raw TOML content of rules for a profile through atomic transaction."""
    profile_id = request.path_params["profile_id"]
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    raw_content = body.get("raw_content")
    if raw_content is None:
        return JSONResponse({"error": "Missing 'raw_content' in payload"}, status_code=400)

    actor = body.get("actor", "admin")
    tx = ProfileConfigTransaction(_PROJECT_ROOT)
    try:
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": raw_content}, actor=actor)
        return _mutation_response(
            profile_id, "Rules updated successfully", commit_hash, bundle_hash
        )
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to save rules: {exc}"}, status_code=500)


async def add_rule_entry(request: Request) -> JSONResponse:
    """Add a new rule to a profile's ruleset atomically."""
    profile_id = request.path_params["profile_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": f"Rules file for '{profile_id}' not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    try:
        current_content = rules_file.read_text(encoding="utf-8")
        data = load_rules_doc(current_content)
        data = add_rule(
            data,
            rule_id=str(body.get("id", "")),
            priority=str(body.get("priority", "")),
            description=str(body.get("description", "")),
            enabled=bool(body.get("enabled", True)),
            criteria=body.get("criteria"),
        )
        updated_content = serialize_rules(data)

        tx = ProfileConfigTransaction(_PROJECT_ROOT)
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": updated_content})
        return _mutation_response(
            profile_id,
            "Rule added successfully",
            commit_hash,
            bundle_hash,
            status_code=201,
            rule_id=body.get("id"),
        )
    except RuleValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to add rule: {exc}"}, status_code=500)


async def update_rule_entry(request: Request) -> JSONResponse:
    """Update an existing rule in a profile's ruleset atomically."""
    profile_id = request.path_params["profile_id"]
    rule_id = request.path_params["rule_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": f"Rules file for '{profile_id}' not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    try:
        current_content = rules_file.read_text(encoding="utf-8")
        data = load_rules_doc(current_content)
        allowed_fields = {"new_rule_id", "priority", "description", "enabled", "criteria"}
        update_fields = {key: value for key, value in body.items() if key in allowed_fields}
        data = update_rule(data, rule_id, **update_fields)
        updated_content = serialize_rules(data)

        tx = ProfileConfigTransaction(_PROJECT_ROOT)
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": updated_content})
        return _mutation_response(
            profile_id,
            f"Rule '{rule_id}' updated successfully",
            commit_hash,
            bundle_hash,
        )
    except RuleValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to update rule: {exc}"}, status_code=500)


async def delete_rule_entry(request: Request) -> JSONResponse:
    """Delete a rule from a profile's ruleset atomically."""
    profile_id = request.path_params["profile_id"]
    rule_id = request.path_params["rule_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": f"Rules file for '{profile_id}' not found"}, status_code=404)

    try:
        current_content = rules_file.read_text(encoding="utf-8")
        data = load_rules_doc(current_content)
        data = delete_rule(data, rule_id)
        updated_content = serialize_rules(data)

        tx = ProfileConfigTransaction(_PROJECT_ROOT)
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": updated_content})
        return _mutation_response(
            profile_id,
            f"Rule '{rule_id}' deleted successfully",
            commit_hash,
            bundle_hash,
        )
    except RuleValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to delete rule: {exc}"}, status_code=500)


async def toggle_rule_entry(request: Request) -> JSONResponse:
    """Toggle enable/disable status for a rule in a profile's ruleset atomically."""
    profile_id = request.path_params["profile_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": f"Rules file for '{profile_id}' not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    rule_id = body.get("rule_id")
    enabled = body.get("enabled")
    if rule_id is None or enabled is None:
        return JSONResponse({"error": "Missing 'rule_id' or 'enabled' in payload"}, status_code=400)

    try:
        current_content = rules_file.read_text(encoding="utf-8")
        data = load_rules_doc(current_content)
        data = toggle_rule(data, rule_id, bool(enabled))
        updated_content = serialize_rules(data)

        tx = ProfileConfigTransaction(_PROJECT_ROOT)
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": updated_content})
        return _mutation_response(
            profile_id,
            f"Rule '{rule_id}' toggled to {'enabled' if enabled else 'disabled'}",
            commit_hash,
            bundle_hash,
        )
    except RuleValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to toggle rule: {exc}"}, status_code=500)


async def update_catalog_entry(request: Request) -> JSONResponse:
    """Replace one catalog list in a profile ruleset atomically."""
    profile_id = request.path_params["profile_id"]
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": f"Rules file for '{profile_id}' not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    catalog_name = body.get("name")
    items = body.get("items")
    if not isinstance(catalog_name, str) or not isinstance(items, list):
        return JSONResponse({"error": "Payload requires string 'name' and array 'items'"}, status_code=400)

    try:
        current_content = rules_file.read_text(encoding="utf-8")
        data = update_catalog(load_rules_doc(current_content), catalog_name, items)
        updated_content = serialize_rules(data)
        commit_hash, bundle_hash = ProfileConfigTransaction(_PROJECT_ROOT).commit(
            profile_id, {"rules.toml": updated_content}, actor=body.get("actor", "admin")
        )
        return _mutation_response(
            profile_id,
            f"Catalog '{catalog_name}' updated successfully",
            commit_hash,
            bundle_hash,
            catalog_name=catalog_name,
        )
    except RuleValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to update catalog: {exc}"}, status_code=500)
