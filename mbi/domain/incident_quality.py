"""Typed evidence and conservative matching diagnostics; never overrides a decision."""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, is_dataclass
from typing import Any, cast

from mbi.domain.incidents import ObservationFeatures

_FEATURE_FIELDS = (
    "identifiers",
    "actors",
    "malware",
    "victims",
    "vendors_products",
    "identity_by_rule",
)


def typed_identities(features: Mapping[str, Iterable[str]]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for field, kind in (
        ("identifiers", "identifier"),
        ("actors", "actor"),
        ("malware", "malware"),
        ("victims", "victim"),
        ("vendors_products", "product"),
    ):
        for raw in features.get(field, ()):
            value = " ".join(raw.split())
            actual_kind = "cve" if re.fullmatch(r"CVE-\d{4}-\d{4,}", value, re.IGNORECASE) else kind
            value = value.upper() if actual_kind == "cve" else value.casefold()
            item = {"type": actual_kind, "value": value}
            if value and item not in result:
                result.append(item)
    return result


def fact_history(facts: Iterable[Any]) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for index, value in enumerate(facts):
        item = asdict(cast(Any, value)) if is_dataclass(value) else dict(value)
        explicit = item.get("fact_id")
        identifier = (
            explicit
            or "legacy-"
            + hashlib.sha256(json.dumps([item, index], sort_keys=True).encode()).hexdigest()[:16]
        )
        if identifier in by_id:
            raise ValueError("duplicate fact id")
        supersedes, retracts = item.get("supersedes"), item.get("retracts")
        if supersedes and retracts:
            raise ValueError("fact cannot supersede and retract together")
        target = supersedes or retracts
        if target:
            if target not in by_id or target == identifier:
                raise ValueError("fact reference must identify an earlier fact")
            by_id[target]["status"] = "superseded" if supersedes else "retracted"
        item.update(
            {
                "fact_id": identifier,
                "status": "retraction" if retracts else "current",
                "evidence": list(item.get("evidence", ())),
            }
        )
        history.append(item)
        by_id[identifier] = item
    return history


def rule_warnings(rules: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    warnings: list[dict[str, str]] = []
    for rule in rules:
        dedup = rule.get("dedup", {}) or {}
        if not rule.get("enabled", True) or not dedup.get("enabled"):
            continue
        fields = set(dedup.get("identity_fields", ()))
        messages = []
        if not dedup.get("material_fact_types"):
            messages.append(
                (
                    "empty_material_types",
                    "Fact mới có thể bị suppression vì material_fact_types rỗng.",
                )
            )
        if len(fields) <= 1:
            messages.append(
                (
                    "broad_identity",
                    "Một entity duy nhất có thể gom nhiều sự việc; kiểm tra mẫu trước khi áp dụng.",
                )
            )
        if dedup.get("ttl_hours") == "unlimited":
            messages.append(
                (
                    "unlimited_identity",
                    "Identity tồn tại vô hạn; tin nhiều năm sau có thể bị coi là cùng sự việc.",
                )
            )
        warnings.extend(
            {"rule_id": rule["id"], "code": code, "message": message} for code, message in messages
        )
    return warnings


def shadow_identity(
    features: ObservationFeatures | Mapping[str, Any],
    candidates: Iterable[Any],
) -> dict[str, Any]:
    """Compare identity overlap against candidates without ever changing a decision."""
    feature_map: Mapping[str, Any]
    if isinstance(features, Mapping):
        feature_map = features
    elif is_dataclass(features) and not isinstance(features, type):
        feature_map = {name: getattr(features, name, ()) for name in _FEATURE_FIELDS}
    else:
        raise TypeError(f"unsupported features: {type(features).__name__}")
    identities = typed_identities(feature_map)
    values = {i["value"] for i in identities}
    events = {
        str(value).strip().casefold()
        for mapping in feature_map.get("identity_by_rule", {}).values()
        for key, value in mapping.items()
        if key in {"event_id", "campaign_id"} and value
    }
    eligible: list[str] = []
    overlaps: list[str] = []
    for candidate in candidates:
        candidate_map: Mapping[str, Any]
        if isinstance(candidate, Mapping):
            candidate_map = candidate
        elif is_dataclass(candidate) and not isinstance(candidate, type):
            candidate_map = {
                "incident_id": getattr(candidate, "incident_id", ""),
                "identity_keys": getattr(candidate, "identity_keys", ()),
                "current_facts": [
                    {"type": getattr(f, "type", ""), "value": getattr(f, "value", "")}
                    for f in getattr(candidate, "current_facts", ())
                ],
            }
        else:
            continue
        keys = {str(value).strip().casefold() for value in candidate_map.get("identity_keys", ())}
        overlap = {value.casefold() for value in values} & keys
        candidate_events = {
            str(f["value"]).strip().casefold()
            for f in candidate_map.get("current_facts", ())
            if f.get("type") in {"event_id", "campaign_id"}
        }
        if overlap:
            overlaps.append(str(candidate_map["incident_id"]))
        if overlap and events & candidate_events:
            eligible.append(str(candidate_map["incident_id"]))
    return {
        "mode": "shadow",
        "decision": "same_incident" if len(eligible) == 1 else "uncertain",
        "candidate_ids": sorted(eligible),
        "entity_overlap_ids": sorted(overlaps),
        "reason": "event_evidence" if len(eligible) == 1 else "entity_is_not_incident",
        "typed_identities": identities,
    }
