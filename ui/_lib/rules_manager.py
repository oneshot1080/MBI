"""Security rules management library for MTI admin console.

Provides structured parsing, querying, adding, updating, toggling, and deleting
rules entries in profile rulesets (e.g. config/profiles/<id>/rules.toml).
"""

from __future__ import annotations

import copy
from collections.abc import Iterable
from typing import Any

import toml  # type: ignore[import-untyped]

try:
    import tomllib
except ImportError:
    tomllib = None  # type: ignore[assignment]


class RuleValidationError(ValueError):
    """Raised when a rule definition fails validation constraints."""


def _validate_dedup(  # noqa: C901
    value: dict[str, Any],
    allowed_fields: Iterable[str] | None = None,
) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("enabled", False), bool):
        raise RuleValidationError("dedup.enabled must be boolean")
    ttl = value.get("ttl_hours", "unlimited")
    if isinstance(ttl, bool) or not (ttl == "unlimited" or isinstance(ttl, int) and ttl > 0):
        raise RuleValidationError("dedup.ttl_hours must be a positive integer or 'unlimited'")
    secondary_ttl = value.get("secondary_ttl_hours")
    if secondary_ttl is not None:
        if isinstance(secondary_ttl, bool) or not isinstance(secondary_ttl, int) or secondary_ttl <= 0:
            raise RuleValidationError("dedup.secondary_ttl_hours must be a positive integer")
    fields = value.get("identity_fields", [])
    if not isinstance(fields, list) or len(fields) != len(set(fields)) or not all(isinstance(item, str) and item.strip() for item in fields):
        raise RuleValidationError("dedup.identity_fields must be a unique string array")
    key_groups = value.get("identity_key_groups", [])
    if not isinstance(key_groups, list):
        raise RuleValidationError("dedup.identity_key_groups must be an array of string arrays")
    for grp in key_groups:
        if not isinstance(grp, list) or not grp or len(grp) != len(set(grp)) or not all(isinstance(item, str) and item.strip() for item in grp):
            raise RuleValidationError("dedup.identity_key_groups entries must be non-empty unique string arrays")
    if value.get("enabled") and not fields and not key_groups:
        raise RuleValidationError("dedup.identity_fields is required when dedup is enabled")

    material_facts = value.get("material_fact_types", [])
    if not isinstance(material_facts, list) or not all(isinstance(item, str) and item.strip() for item in material_facts):
        raise RuleValidationError("dedup.material_fact_types must be a string array")

    if allowed_fields is not None:
        allowed_set = set(allowed_fields)
        for field in fields:
            if field not in allowed_set:
                raise RuleValidationError(f"identity field '{field}' not found in profile metadata")
        for grp in key_groups:
            for field in grp:
                if field not in allowed_set:
                    raise RuleValidationError(f"identity field '{field}' not found in profile metadata")
        for mfield in material_facts:
            if mfield not in allowed_set:
                raise RuleValidationError(f"material fact field '{mfield}' not found in profile metadata")

    return copy.deepcopy(value)


def _validate_admission(
    value: dict[str, Any],
    allowed_fields: Iterable[str] | None = None,
) -> dict[str, list[str]]:
    if not isinstance(value, dict):
        raise RuleValidationError("admission must be a dictionary")
    allowed_set = set(allowed_fields) if allowed_fields is not None else None
    result: dict[str, list[str]] = {}
    for key, allowed in value.items():
        if not isinstance(key, str) or not key.strip():
            raise RuleValidationError("admission field key must be non-empty string")
        if allowed_set is not None and key not in allowed_set:
            raise RuleValidationError(f"admission field '{key}' not found in profile metadata")
        if not isinstance(allowed, list) or not allowed or any(not isinstance(item, str) or not item.strip() for item in allowed):
            raise RuleValidationError(f"admission['{key}'] must be a non-empty string array")
        result[key] = [str(item).strip() for item in allowed]
    return result


def load_rules_doc(toml_content: str) -> dict[str, Any]:
    """Parse TOML content into a structured rules dictionary."""
    try:
        if tomllib is not None:
            data = tomllib.loads(toml_content)
        else:
            data = toml.loads(toml_content)
    except Exception as error:
        raise RuleValidationError(f"Invalid TOML format: {error}") from error

    if "rules" not in data:
        data["rules"] = {}
    if "entries" not in data["rules"]:
        data["rules"]["entries"] = []
    if "catalogs" not in data["rules"]:
        data["rules"]["catalogs"] = {}
    if "priorities" not in data["rules"]:
        data["rules"]["priorities"] = {
            "critical": 100,
            "high": 80,
            "medium": 50,
            "low": 20,
        }
    return data


def get_rules(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return all rule entry objects."""
    entries = data.get("rules", {}).get("entries", [])
    if not isinstance(entries, list):
        return []
    return list(entries)


def get_rule_by_id(data: dict[str, Any], rule_id: str) -> dict[str, Any] | None:
    """Find a specific rule entry by its unique ID."""
    for entry in get_rules(data):
        if entry.get("id") == rule_id:
            return entry
    return None


def get_catalogs(data: dict[str, Any]) -> dict[str, list[str]]:
    """Return configured catalogs as a mapping of name to items list."""
    catalogs = data.get("rules", {}).get("catalogs", {})
    if not isinstance(catalogs, dict):
        return {}
    return {k: list(v) if isinstance(v, list) else [] for k, v in catalogs.items()}


def get_priorities(data: dict[str, Any]) -> list[str]:
    """Return ordered list of priority names from critical to low."""
    priorities = data.get("rules", {}).get("priorities", {})
    if isinstance(priorities, dict) and priorities:
        # Sort by weight descending
        sorted_p = sorted(
            priorities.items(),
            key=lambda x: int(x[1]) if isinstance(x[1], (int, float)) else 0,
            reverse=True,
        )
        return [k for k, _ in sorted_p]
    return ["critical", "high", "medium", "low"]


def add_rule(
    data: dict[str, Any],
    rule_id: str,
    priority: str,
    description: str,
    enabled: bool = True,
    criteria: dict[str, Any] | None = None,
    dedup: dict[str, Any] | None = None,
    admission: dict[str, Any] | None = None,
    allowed_fields: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Add a new rule entry, ensuring ID uniqueness and priority validity."""
    rule_id = rule_id.strip()
    if not rule_id:
        raise RuleValidationError("Rule ID cannot be empty.")
    if not all(c.isalnum() or c in "-_" for c in rule_id):
        raise RuleValidationError(
            "Rule ID can only contain letters, numbers, hyphens, and underscores."
        )

    if get_rule_by_id(data, rule_id) is not None:
        raise RuleValidationError(f"Rule ID '{rule_id}' already exists.")

    priorities = get_priorities(data)
    if priority not in priorities:
        raise RuleValidationError(f"Priority '{priority}' must be one of {priorities}.")

    new_data = copy.deepcopy(data)
    entry: dict[str, Any] = {
        "id": rule_id,
        "enabled": bool(enabled),
        "priority": priority,
        "description": description.strip(),
    }
    if admission:
        entry["admission"] = _validate_admission(admission, allowed_fields=allowed_fields)
    # The validated profile schema requires every rule to own a criteria table.
    clean_criteria = {
        k: v for k, v in (criteria or {}).items() if v is not None and v != "" and v != []
    }
    entry["criteria"] = clean_criteria
    entry["dedup"] = _validate_dedup(
        dedup or {"enabled": False, "ttl_hours": "unlimited", "identity_fields": [], "material_fact_types": [], "authoritative_sources": []},
        allowed_fields=allowed_fields,
    )

    new_data["rules"]["entries"].append(entry)
    return new_data


def update_rule(  # noqa: C901
    data: dict[str, Any],
    rule_id: str,
    new_rule_id: str | None = None,
    priority: str | None = None,
    description: str | None = None,
    enabled: bool | None = None,
    criteria: dict[str, Any] | None = None,
    dedup: dict[str, Any] | None = None,
    admission: dict[str, Any] | None = None,
    allowed_fields: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Update fields of an existing rule entry."""
    target = get_rule_by_id(data, rule_id)
    if target is None:
        raise RuleValidationError(f"Rule '{rule_id}' not found.")

    new_id = (new_rule_id or rule_id).strip()
    if new_id != rule_id:
        if not all(c.isalnum() or c in "-_" for c in new_id):
            raise RuleValidationError(
                "Rule ID can only contain letters, numbers, hyphens, and underscores."
            )
        if get_rule_by_id(data, new_id) is not None:
            raise RuleValidationError(f"Rule ID '{new_id}' already exists.")

    new_data = copy.deepcopy(data)
    entries = new_data["rules"]["entries"]
    for i, entry in enumerate(entries):
        if entry.get("id") == rule_id:
            updated_entry = dict(entry)
            updated_entry["id"] = new_id
            if priority is not None:
                priorities = get_priorities(data)
                if priority not in priorities:
                    raise RuleValidationError(f"Priority '{priority}' must be one of {priorities}.")
                updated_entry["priority"] = priority
            if description is not None:
                updated_entry["description"] = description.strip()
            if enabled is not None:
                updated_entry["enabled"] = bool(enabled)
            if criteria is not None:
                clean_criteria = {
                    k: v for k, v in criteria.items() if v is not None and v != "" and v != []
                }
                if clean_criteria:
                    updated_entry["criteria"] = clean_criteria
                elif "criteria" in updated_entry:
                    del updated_entry["criteria"]
            if admission is not None:
                clean_adm = _validate_admission(admission, allowed_fields=allowed_fields)
                if clean_adm:
                    updated_entry["admission"] = clean_adm
                elif "admission" in updated_entry:
                    del updated_entry["admission"]
            if dedup is not None:
                updated_entry["dedup"] = _validate_dedup(dedup, allowed_fields=allowed_fields)
            entries[i] = updated_entry
            break

    return new_data


def toggle_rule(data: dict[str, Any], rule_id: str, enabled: bool) -> dict[str, Any]:
    """Toggle enabled status for one rule."""
    return update_rule(data, rule_id, enabled=enabled)


def delete_rule(data: dict[str, Any], rule_id: str) -> dict[str, Any]:
    """Remove a rule entry by ID."""
    if get_rule_by_id(data, rule_id) is None:
        raise RuleValidationError(f"Rule '{rule_id}' not found.")

    new_data = copy.deepcopy(data)
    entries = new_data["rules"]["entries"]
    new_data["rules"]["entries"] = [e for e in entries if e.get("id") != rule_id]
    return new_data


def serialize_rules(data: dict[str, Any]) -> str:
    """Serialize the rules data structure back to clean, valid TOML."""
    return str(toml.dumps(data))


def _validate_catalog_name(catalog_name: str) -> str:
    clean_name = catalog_name.strip()
    if not clean_name:
        raise RuleValidationError("Catalog name cannot be empty.")
    if not all(c.isalnum() or c in "-_" for c in clean_name):
        raise RuleValidationError(
            "Catalog name can only contain letters, numbers, hyphens, and underscores."
        )
    return clean_name


def add_catalog(
    data: dict[str, Any],
    catalog_name: str,
    items: list[str] | None = None,
) -> dict[str, Any]:
    """Create a new catalog in the rules document."""
    clean_name = _validate_catalog_name(catalog_name)
    catalogs = get_catalogs(data)
    if clean_name in catalogs:
        raise RuleValidationError(f"Catalog '{clean_name}' already exists.")

    new_data = copy.deepcopy(data)
    if "rules" not in new_data:
        new_data["rules"] = {}
    if "catalogs" not in new_data["rules"]:
        new_data["rules"]["catalogs"] = {}
    clean_items = [str(item).strip() for item in (items or []) if str(item).strip()]
    new_data["rules"]["catalogs"][clean_name] = clean_items
    return new_data


def delete_catalog(data: dict[str, Any], catalog_name: str) -> dict[str, Any]:
    """Remove a catalog by name from the rules document."""
    clean_name = catalog_name.strip()
    if not clean_name:
        raise RuleValidationError("Catalog name cannot be empty.")
    catalogs = get_catalogs(data)
    if clean_name not in catalogs:
        raise RuleValidationError(f"Catalog '{clean_name}' not found.")

    new_data = copy.deepcopy(data)
    if "rules" in new_data and "catalogs" in new_data["rules"]:
        if clean_name in new_data["rules"]["catalogs"]:
            del new_data["rules"]["catalogs"][clean_name]
    return new_data


def update_catalog(
    data: dict[str, Any],
    catalog_name: str,
    items: list[str],
    new_name: str | None = None,
) -> dict[str, Any]:
    """Update or replace a catalog list in the rules document, optionally renaming it."""
    clean_name = catalog_name.strip()
    if not clean_name:
        raise RuleValidationError("Catalog name cannot be empty.")
    new_data = copy.deepcopy(data)
    if "rules" not in new_data:
        new_data["rules"] = {}
    if "catalogs" not in new_data["rules"]:
        new_data["rules"]["catalogs"] = {}
    clean_items = [str(item).strip() for item in items if str(item).strip()]

    if new_name is not None and new_name.strip() != clean_name:
        clean_new_name = _validate_catalog_name(new_name)
        if clean_new_name in new_data["rules"]["catalogs"]:
            raise RuleValidationError(f"Catalog '{clean_new_name}' already exists.")
        if clean_name in new_data["rules"]["catalogs"]:
            del new_data["rules"]["catalogs"][clean_name]
        new_data["rules"]["catalogs"][clean_new_name] = clean_items
    else:
        new_data["rules"]["catalogs"][clean_name] = clean_items

    return new_data


def add_catalog_item(data: dict[str, Any], catalog_name: str, item: str) -> dict[str, Any]:
    """Add a single item to a catalog if not already present."""
    clean_item = item.strip()
    if not clean_item:
        raise RuleValidationError("Catalog item cannot be empty.")
    catalogs = get_catalogs(data)
    current = catalogs.get(catalog_name, [])
    if clean_item in current:
        return data
    updated = list(current) + [clean_item]
    return update_catalog(data, catalog_name, updated)
