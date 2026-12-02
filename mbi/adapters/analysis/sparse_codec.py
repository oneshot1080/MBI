"""Compact sparse extraction JSON codec (v2) for locally fine-tuned MBI models."""

from __future__ import annotations

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from typing import Any

from mbi.application.stages import JsonObject
from mbi.errors import AnalysisError

SPARSE_PROMPT_PROFILE = "mbi_finetuned_sparse"

_DISPOSITION_MAP = {
    "E": "excluded",
    "EXCLUDED": "excluded",
    "M": "matched",
    "MATCHED": "matched",
    "D": "duplicate",
    "DUPLICATE": "duplicate",
}


def _clean_str_list(raw: Any, *, lowercase: bool = False) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        val = str(item).strip()
        if lowercase:
            val = val.casefold()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def _build_identity_by_rule(  # noqa: C901
    rules: list[str],
    *,
    identifiers: list[str],
    vendors_products: list[str],
    malware: list[str],
    actors: list[str],
    victims: list[str],
    release_cycle: str | None,
    advisory_id: str | None,
) -> dict[str, dict[str, str]]:
    """Derive structured schema-compliant `identity_by_rule` mapping from sparse v2 entities."""
    ident_map: dict[str, dict[str, str]] = {}
    for rid in rules:
        entry: dict[str, str] = {}
        if "bulletin" in rid or "advisory" in rid:
            if advisory_id:
                entry["advisory_id"] = advisory_id
                if vendors_products:
                    vendor = vendors_products[0].split(";", 1)[0].strip()
                    if vendor:
                        entry["vendor"] = vendor
            if release_cycle:
                entry["release_cycle"] = release_cycle
        elif "malware" in rid:
            if malware:
                entry["malware"] = "; ".join(malware)
            if actors:
                entry["actors"] = "; ".join(actors)
            if victims:
                entry["victims"] = "; ".join(victims)
            if vendors_products:
                entry["vendors_products"] = "; ".join(vendors_products)
        elif "intrusion" in rid:
            if victims:
                entry["victims"] = "; ".join(victims)
            if actors:
                entry["actors"] = "; ".join(actors)
            if vendors_products:
                entry["vendors_products"] = "; ".join(vendors_products)
        else:
            if identifiers:
                entry["identifiers"] = "; ".join(identifiers)
            if vendors_products:
                entry["vendors_products"] = "; ".join(vendors_products)
        if entry:
            ident_map[rid] = entry
    return ident_map


def _sanitize_sparse_rules(
    rules: list[str], tags: list[str], allowed_rule_ids: AbstractSet[str] | None
) -> list[str]:
    """Keep enabled rules; rescue leaked tag tokens into tags or reject if no valid rule remains."""
    if allowed_rule_ids is None or not rules:
        return rules
    valid_rules = [rule for rule in rules if rule in allowed_rule_ids]
    unknown_rules = [rule for rule in rules if rule not in allowed_rule_ids]
    if not unknown_rules:
        return rules
    if not valid_rules:
        raise AnalysisError(
            f"Invalid sparse extraction rule id(s): {', '.join(unknown_rules)}",
            retryable=False,
        )
    for extra in unknown_rules:
        low = extra.casefold()
        if low and low not in tags:
            tags.append(low)
    return valid_rules


def expand_sparse_extraction(
    parsed: Mapping[str, Any],
    expected_ids: set[int] | None = None,
    *,
    allowed_rule_ids: AbstractSet[str] | None = None,
) -> JsonObject:
    """Expand sparse fine-tuned output (`{"a": [...]}`) into MBI extraction v1 schema.

    Full-schema payloads already containing ``"accounts"`` are passed through unchanged.
    """
    if "accounts" in parsed:
        return dict(parsed)

    raw_items = parsed.get("a")
    if isinstance(raw_items, Mapping):
        item_list: list[dict[str, Any]] = [
            {"id": key, **(val if isinstance(val, Mapping) else {})}
            for key, val in raw_items.items()
        ]
    elif isinstance(raw_items, list):
        item_list = [dict(x) for x in raw_items if isinstance(x, Mapping)]
    else:
        raise AnalysisError(
            "Invalid sparse extraction output: missing 'a' list or mapping",
            retryable=False,
        )

    accounts: list[dict[str, Any]] = []
    fallback_single_id = next(iter(expected_ids)) if expected_ids and len(expected_ids) == 1 else None

    for obj in item_list:
        raw_id = obj.get("id", obj.get("message_id", fallback_single_id))
        if raw_id is None or not str(raw_id).strip().lstrip("-").isdigit():
            continue
        mid = int(str(raw_id).strip())
        d_code = str(obj.get("d", obj.get("disposition", "E"))).strip().upper()
        disposition = _DISPOSITION_MAP.get(d_code, "excluded")

        rules = _clean_str_list(obj.get("r") if "r" in obj else obj.get("matched_rule_ids"))
        summary = str(obj.get("s") or obj.get("summary") or "").strip()
        tags = _clean_str_list(obj.get("g") if "g" in obj else obj.get("tags"), lowercase=True)
        identifiers = [
            x.upper() if x.lower().startswith("cve-") else x
            for x in _clean_str_list(obj.get("c") if "c" in obj else obj.get("identifiers"))
        ]
        vendors_products = _clean_str_list(obj.get("p") if "p" in obj else obj.get("vendors_products"))
        malware = _clean_str_list(obj.get("m") if "m" in obj else obj.get("malware"))
        actors = _clean_str_list(obj.get("t") if "t" in obj else obj.get("actors"))
        victims = _clean_str_list(obj.get("v") if "v" in obj else obj.get("victims"))
        release_cycle = str(obj.get("rc") or obj.get("release_cycle") or "").strip() or None
        advisory_id = str(obj.get("adv") or obj.get("advisory_id") or "").strip() or None

        if disposition == "matched":
            rules = _sanitize_sparse_rules(rules, tags, allowed_rule_ids)
        if disposition == "matched" and not rules:
            disposition = "excluded"
        if disposition != "matched":
            rules = []

        ident_map = (
            _build_identity_by_rule(
                rules,
                identifiers=identifiers,
                vendors_products=vendors_products,
                malware=malware,
                actors=actors,
                victims=victims,
                release_cycle=release_cycle,
                advisory_id=advisory_id,
            )
            if disposition == "matched"
            else {}
        )

        obs: dict[str, Any] = {
            "identifiers": identifiers if disposition == "matched" else [],
            "actors": actors if disposition == "matched" else [],
            "malware": malware if disposition == "matched" else [],
            "victims": victims if disposition == "matched" else [],
            "vendors_products": vendors_products if disposition == "matched" else [],
            "event_time": None,
            "facts": [],
            "impact": [],
            "exploitation": [],
            "source_role": "news",
            "confidence": 0.9 if disposition == "matched" else 0.95,
            "summary": summary if disposition == "matched" else "",
        }
        if disposition == "matched" and tags:
            obs["tags"] = tags

        account: dict[str, Any] = {
            "message_id": mid,
            "disposition": disposition,
            "matched_rule_ids": rules,
            "evidence": [summary or f"disposition={disposition}"],
            "observation": obs,
        }
        if ident_map:
            account["identity_by_rule"] = ident_map
        accounts.append(account)

    return {"accounts": accounts}
