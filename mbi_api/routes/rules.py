"""Security rules management routes for MBI API."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi_api.profile_transactions import (
    ConfigTransactionError,
    create_profile_config_transaction,
)
from ui._lib.rules_manager import (
    RuleValidationError,
    add_catalog,
    add_rule,
    delete_catalog,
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

_PROJECT_ROOT = Path(os.environ.get("MBI_CONFIG_SOURCE", Path(__file__).resolve().parents[2]))
_PROFILES_DIR = _PROJECT_ROOT / "config" / "profiles"


def _get_rules_file(profile_id: str) -> Path:
    return _PROFILES_DIR / profile_id / "rules.toml"


_CRITERIA_FIELDS: dict[str, dict[str, str]] = {
    "cvss_min": {"label": "CVSS tối thiểu", "kind": "number", "help": "Điểm CVSS tối thiểu cần đạt."},
    "exploitation_signals": {"label": "Tín hiệu khai thác", "kind": "lines", "help": "Mỗi dòng một tín hiệu, ví dụ: zero-day."},
    "product_catalog": {"label": "Catalog sản phẩm", "kind": "catalog", "help": "Chọn một catalog đã khai báo cho profile."},
    "product_catalogs": {"label": "Các catalog sản phẩm", "kind": "catalogs", "help": "Chọn một hoặc nhiều catalog."},
    "technology_product_catalogs": {"label": "Catalog công nghệ/sản phẩm", "kind": "catalogs", "help": "Chọn các catalog công nghệ liên quan."},
    "vendor_catalog": {"label": "Catalog nhà cung cấp", "kind": "catalog", "help": "Chọn catalog vendor cần theo dõi."},
    "country_catalog": {"label": "Catalog quốc gia", "kind": "catalog", "help": "Chọn catalog quốc gia cần theo dõi."},
    "target_catalogs": {"label": "Catalog mục tiêu", "kind": "catalogs", "help": "Chọn các catalog mục tiêu."},
    "platform_catalogs": {"label": "Catalog nền tảng", "kind": "catalogs", "help": "Chọn các catalog nền tảng."},
    "impact_terms": {"label": "Từ khóa tác động", "kind": "lines", "help": "Mỗi dòng một từ khóa hoặc cụm từ."},
    "severity_terms": {"label": "Từ khóa mức độ", "kind": "lines", "help": "Mỗi dòng một từ khóa hoặc cụm từ."},
    "security_event_terms": {"label": "Từ khóa sự kiện bảo mật", "kind": "lines", "help": "Mỗi dòng một từ khóa hoặc cụm từ."},
    "banking_relevance_terms": {"label": "Từ khóa liên quan ngân hàng", "kind": "lines", "help": "Mỗi dòng một từ khóa hoặc cụm từ."},
    "malware_novelty_evidence": {"label": "Bằng chứng mã độc mới", "kind": "text", "help": "Mô tả hoặc từ khóa bằng chứng cần có."},
    "requires_explicit_source_evidence": {"label": "Bắt buộc có bằng chứng nguồn", "kind": "boolean", "help": "Chỉ khớp khi nguồn thể hiện rõ bằng chứng."},
}


def _load_profile_fields(profile_id: str) -> list[dict[str, Any]]:
    schema_file = _PROFILES_DIR / profile_id / "schemas" / "extraction.schema.json"
    if not schema_file.exists():
        return []
    try:
        import json
        content = json.loads(schema_file.read_text(encoding="utf-8"))
        fields = content.get("x-mbi-fields", [])
        if isinstance(fields, list):
            return fields
    except Exception:
        pass
    return []


def _rule_schema(data: dict[str, Any]) -> dict[str, Any]:
    """Describe the structured editor without exposing raw JSON to operators."""
    criteria = [rule.get("criteria") for rule in get_rules(data)]
    discovered = {key for item in criteria if isinstance(item, dict) for key in item}
    fields: list[dict[str, Any]] = []
    for key in sorted(set(_CRITERIA_FIELDS.keys()) | discovered):
        definition = _CRITERIA_FIELDS.get(key)
        if definition is None:
            value = next((item.get(key) for item in criteria if isinstance(item, dict) and key in item), "")
            kind = "lines" if isinstance(value, list) else "boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else "text"
            definition = {"label": key.replace("_", " ").title(), "kind": kind, "help": "Trường điều kiện hiện có của profile."}
        fields.append({"key": key, "required": False, **definition})
    return {"required": ["id", "priority", "description"], "optional": ["enabled", "criteria", "dedup", "admission"], "fields": fields}


def _mutation_response(
    profile_id: str,
    message: str,
    commit_hash: str,
    bundle_hash: str,
    *,
    request: Request | None = None,
    status_code: int = 200,
    **extra: Any,
) -> JSONResponse:
    if request is not None:
        realtime_manager = getattr(request.app.state, "realtime_manager", None)
        if realtime_manager is not None:
            asyncio.create_task(realtime_manager.restart_profile(profile_id))
    return JSONResponse(
        {
            "profile_id": profile_id,
            "message": message,
            "commit": commit_hash,
            "bundle_hash": bundle_hash,
            "deployment_state": "applied_locally",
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
        profile_fields = _load_profile_fields(profile_id)
        from mbi.domain.incident_quality import rule_warnings
        return JSONResponse(
            {
                "profile_id": profile_id,
                "file_path": str(rules_file.relative_to(_PROJECT_ROOT)),
                "rules": get_rules(data),
                "catalogs": get_catalogs(data),
                "priorities": get_priorities(data),
                "rule_schema": _rule_schema(data),
                "profile_fields": profile_fields,
                "warnings": rule_warnings(get_rules(data)),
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
    tx = create_profile_config_transaction(_PROJECT_ROOT)
    try:
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": raw_content}, actor=actor)
        return _mutation_response(
            profile_id, "Rules updated successfully", commit_hash, bundle_hash, request=request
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
        profile_fields = _load_profile_fields(profile_id)
        allowed_field_keys = {f["key"] for f in profile_fields} if profile_fields else None
        data = add_rule(
            data,
            rule_id=str(body.get("id", "")),
            priority=str(body.get("priority", "")),
            description=str(body.get("description", "")),
            enabled=bool(body.get("enabled", True)),
            criteria=body.get("criteria"),
            dedup=body.get("dedup"),
            admission=body.get("admission"),
            allowed_fields=allowed_field_keys,
        )
        updated_content = serialize_rules(data)

        tx = create_profile_config_transaction(_PROJECT_ROOT)
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": updated_content})
        return _mutation_response(
            profile_id,
            "Rule added successfully",
            commit_hash,
            bundle_hash,
            request=request,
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
        profile_fields = _load_profile_fields(profile_id)
        allowed_field_keys = {f["key"] for f in profile_fields} if profile_fields else None
        allowed_body_keys = {"new_rule_id", "priority", "description", "enabled", "criteria", "dedup", "admission"}
        update_fields = {key: value for key, value in body.items() if key in allowed_body_keys}
        data = update_rule(data, rule_id, allowed_fields=allowed_field_keys, **update_fields)
        updated_content = serialize_rules(data)

        tx = create_profile_config_transaction(_PROJECT_ROOT)
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": updated_content})
        return _mutation_response(
            profile_id,
            f"Rule '{rule_id}' updated successfully",
            commit_hash,
            bundle_hash,
            request=request,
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

        tx = create_profile_config_transaction(_PROJECT_ROOT)
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": updated_content})
        return _mutation_response(
            profile_id,
            f"Rule '{rule_id}' deleted successfully",
            commit_hash,
            bundle_hash,
            request=request,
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

        tx = create_profile_config_transaction(_PROJECT_ROOT)
        commit_hash, bundle_hash = tx.commit(profile_id, {"rules.toml": updated_content})
        return _mutation_response(
            profile_id,
            f"Rule '{rule_id}' toggled to {'enabled' if enabled else 'disabled'}",
            commit_hash,
            bundle_hash,
            request=request,
        )
    except RuleValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to toggle rule: {exc}"}, status_code=500)


async def add_catalog_entry(request: Request) -> JSONResponse:
    """Create a new catalog list in a profile ruleset atomically."""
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
    items = body.get("items", [])
    if not isinstance(catalog_name, str) or not isinstance(items, list):
        return JSONResponse({"error": "Payload requires string 'name' and array 'items'"}, status_code=400)

    try:
        current_content = rules_file.read_text(encoding="utf-8")
        data = add_catalog(load_rules_doc(current_content), catalog_name, items)
        updated_content = serialize_rules(data)
        commit_hash, bundle_hash = create_profile_config_transaction(_PROJECT_ROOT).commit(
            profile_id, {"rules.toml": updated_content}, actor=body.get("actor", "admin")
        )
        clean_name = catalog_name.strip()
        return _mutation_response(
            profile_id,
            f"Catalog '{clean_name}' created successfully",
            commit_hash,
            bundle_hash,
            request=request,
            status_code=201,
            catalog_name=clean_name,
        )
    except RuleValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to create catalog: {exc}"}, status_code=500)


async def update_catalog_entry(request: Request) -> JSONResponse:
    """Replace one catalog list in a profile ruleset atomically."""
    profile_id = request.path_params["profile_id"]
    catalog_name_from_path = request.path_params.get("catalog_name")
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": f"Rules file for '{profile_id}' not found"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    catalog_name = catalog_name_from_path or body.get("name")
    new_name = body.get("new_name")
    items = body.get("items")
    if not isinstance(catalog_name, str) or not isinstance(items, list):
        return JSONResponse({"error": "Payload requires string 'name' and array 'items'"}, status_code=400)

    try:
        current_content = rules_file.read_text(encoding="utf-8")
        data = update_catalog(load_rules_doc(current_content), catalog_name, items, new_name=new_name)
        updated_content = serialize_rules(data)
        commit_hash, bundle_hash = create_profile_config_transaction(_PROJECT_ROOT).commit(
            profile_id, {"rules.toml": updated_content}, actor=body.get("actor", "admin")
        )
        effective_name = new_name.strip() if (new_name and isinstance(new_name, str) and new_name.strip()) else catalog_name.strip()
        return _mutation_response(
            profile_id,
            f"Catalog '{effective_name}' updated successfully",
            commit_hash,
            bundle_hash,
            request=request,
            catalog_name=effective_name,
        )
    except RuleValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to update catalog: {exc}"}, status_code=500)


async def delete_catalog_entry(request: Request) -> JSONResponse:
    """Delete a catalog from a profile ruleset atomically."""
    profile_id = request.path_params["profile_id"]
    catalog_name = request.path_params.get("catalog_name")
    rules_file = _get_rules_file(profile_id)
    if not rules_file.exists():
        return JSONResponse({"error": f"Rules file for '{profile_id}' not found"}, status_code=404)

    if not catalog_name:
        try:
            body = await request.json()
            if isinstance(body, dict):
                catalog_name = body.get("name")
        except Exception:
            pass

    if not isinstance(catalog_name, str) or not catalog_name.strip():
        return JSONResponse({"error": "Catalog name is required"}, status_code=400)

    try:
        current_content = rules_file.read_text(encoding="utf-8")
        data = delete_catalog(load_rules_doc(current_content), catalog_name)
        updated_content = serialize_rules(data)
        commit_hash, bundle_hash = create_profile_config_transaction(_PROJECT_ROOT).commit(
            profile_id, {"rules.toml": updated_content}, actor="admin"
        )
        clean_name = catalog_name.strip()
        return _mutation_response(
            profile_id,
            f"Catalog '{clean_name}' deleted successfully",
            commit_hash,
            bundle_hash,
            request=request,
            catalog_name=clean_name,
        )
    except RuleValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to delete catalog: {exc}"}, status_code=500)

