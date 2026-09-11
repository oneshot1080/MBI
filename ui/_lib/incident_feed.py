"""Incident feed and source visualization for MTI admin console."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ui._lib.config_bundle import resolve_profile_database, resolve_state_dir

_DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "production.toml"


@dataclass(frozen=True, slots=True)
class IncidentCard:
    """Read-only presentation model for an incident and its origin."""

    incident_id: str
    matched_rules: tuple[dict[str, str], ...]
    severity: str
    first_seen_at: str
    last_seen_at: str
    observation_count: int
    revision_count: int
    threat_actor: str | None
    targets: tuple[str, ...]
    cves: tuple[str, ...]
    affected_products: tuple[str, ...]
    evidence_summary: tuple[str, ...]
    source_message_id: int | None
    source_url: str | None
    summary: str = ""
    legacy_rule_trace_missing: bool = False
    profile_data: dict[str, Any] | None = None


def format_source_url(
    channel: str | None,
    message_id: int | None,
    canonical_url: str | None = None,
) -> str | None:
    """Build a direct clickable URL to the origin message if possible."""
    if canonical_url and canonical_url.strip():
        return canonical_url.strip()
    if message_id is None:
        return None
    if not channel or not channel.strip():
        return None

    ch = channel.strip()
    # Already a full URL
    if ch.startswith("https://t.me/"):
        return f"{ch.rstrip('/')}/{message_id}"
    # @channel_name or channel_name
    if ch.startswith("@"):
        return f"https://t.me/{ch[1:]}/{message_id}"
    # Numeric channel ID with -100 prefix (e.g. -1001234567890)
    if ch.startswith("-100"):
        return f"https://t.me/c/{ch[4:]}/{message_id}"
    # Numeric channel ID without -100
    if ch.isdigit():
        return f"https://t.me/c/{ch}/{message_id}"
    # Alphanumeric username without @
    return f"https://t.me/{ch}/{message_id}"


def _derive_severity(_label: str, facts: list[dict[str, Any]]) -> str:
    """Derive severity badge based on facts and event classification."""
    has_critical = False
    has_high = False

    ev_lower = _label.lower()
    if any(
        k in ev_lower
        for k in (
            "rce",
            "critical",
            "zero-day",
            "root",
            "bypass",
            "outage",
            "gián đoạn",
            "ngừng trệ",
            "đình trệ",
        )
    ):
        return "CRITICAL"

    for fact in facts:
        val = str(fact.get("value", "")).lower()
        fact_type = str(fact.get("type", "")).lower()
        if "cvss" in fact_type or "cvss" in val:
            try:
                parts = val.replace(":", " ").replace("/", " ").split()
                for p in parts:
                    try:
                        score = float(p)
                        if score >= 9.0:
                            return "CRITICAL"
                        if score >= 7.0:
                            has_high = True
                    except ValueError:
                        pass
            except Exception:
                pass
        if any(
            k in val
            for k in (
                "rce",
                "remote code execution",
                "critical",
                "elevation of privilege",
                "outage",
                "sập hệ thống",
                "mất kết nối",
            )
        ):
            has_critical = True
        elif any(
            k in val
            for k in (
                "high",
                "exploit in the wild",
                "active exploitation",
                "lỗi chuyển tiền",
                "treo app",
            )
        ):
            has_high = True

    if has_critical:
        return "CRITICAL"
    if has_high or any(k in ev_lower for k in ("vulnerability", "malware", "high", "sự cố", "lỗi")):
        return "HIGH"
    return "MEDIUM"


def _parse_facts_payload(facts_raw: str) -> list[dict[str, Any]]:
    if not facts_raw:
        return []
    try:
        parsed = json.loads(facts_raw)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


_CVE_REGEX = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)

_PRODUCT_FACT_TYPES = (
    "product",
    "vendor",
    "platform",
    "banking_service",
    "service",
    "dịch vụ",
    "hệ thống",
    "affected_product",
    "affected_products",
    "affected_system",
    "affected_systems",
    "software",
    "technology",
    "app",
    "application",
    "target_product",
    "vendors_products",
    "vendor_product",
    "affected_service",
    "package",
    "component",
    "module",
)

_TARGET_FACT_TYPES = (
    "target",
    "victim",
    "sector",
    "channel",
    "kênh",
    "organization",
    "company",
    "institution",
    "affected_organization",
)

_THREAT_ACTOR_FACT_TYPES = (
    "threat_actor",
    "actor",
    "attacker",
    "group",
    "apt",
    "ransomware_group",
)


def _scan_cves(text: str, add_cve_fn: Any) -> None:
    for match in _CVE_REGEX.findall(text):
        add_cve_fn(match)


def _extract_from_features(
    features_list: list[dict[str, Any]],
    add_cve_fn: Any,
    add_product_fn: Any,
    add_target_fn: Any,
) -> str | None:
    found_actor: str | None = None
    for feat in features_list:
        for ident in feat.get("identifiers", []):
            if isinstance(ident, str):
                _scan_cves(ident, add_cve_fn)
        for vp in feat.get("vendors_products", []):
            if isinstance(vp, str):
                add_product_fn(vp)
        if not found_actor:
            for act in feat.get("actors", []):
                if isinstance(act, str) and act.strip():
                    found_actor = act.strip()
                    break
        for vic in feat.get("victims", []):
            if isinstance(vic, str):
                add_target_fn(vic)
        for obs_fact in feat.get("facts", []):
            if isinstance(obs_fact, dict):
                fval = str(obs_fact.get("value", ""))
                _scan_cves(fval, add_cve_fn)
                ftype = str(obs_fact.get("type", "")).lower()
                if any(pt in ftype for pt in _PRODUCT_FACT_TYPES):
                    add_product_fn(fval)
    return found_actor


def _extract_from_identity(identity_keys: list[str], add_cve_fn: Any) -> str | None:
    found_actor: str | None = None
    for item in identity_keys:
        if isinstance(item, str):
            _scan_cves(item, add_cve_fn)
            if not found_actor and not _CVE_REGEX.match(item.strip()) and len(item.split()) <= 4:
                found_actor = item.strip()
    return found_actor


def _extract_from_facts(
    facts: list[dict[str, Any]],
    add_cve_fn: Any,
    add_product_fn: Any,
    add_target_fn: Any,
    evidence_list: list[str],
) -> str | None:
    found_actor: str | None = None
    for f in facts:
        ftype = str(f.get("type", "")).lower()
        val = str(f.get("value", "")).strip()
        ev_items = f.get("evidence", [])
        if isinstance(ev_items, list):
            for e in ev_items:
                e_str = str(e).strip()
                if e_str:
                    evidence_list.append(e_str)
                    _scan_cves(e_str, add_cve_fn)

        _scan_cves(val, add_cve_fn)

        if ftype in ("cve", "vulnerability_id"):
            add_cve_fn(val)
        elif any(at in ftype for at in _THREAT_ACTOR_FACT_TYPES) and not found_actor and val:
            found_actor = val
        elif any(tt in ftype for tt in _TARGET_FACT_TYPES) and val:
            add_target_fn(val)
        elif any(pt in ftype for pt in _PRODUCT_FACT_TYPES) and val:
            add_product_fn(val)
        elif ftype in ("error_code", "mã lỗi", "lỗi", "issue") and val:
            add_target_fn(val)
    return found_actor


def _extract_incident_entities(
    facts: list[dict[str, Any]],
    identity_keys: list[str] | None = None,
    features_list: list[dict[str, Any]] | None = None,
) -> tuple[str | None, list[str], list[str], list[str], list[str]]:
    targets: list[str] = []
    cves: list[str] = []
    products: list[str] = []
    evidence_list: list[str] = []

    def _add_cve(val: str) -> None:
        clean = val.strip().upper()
        if _CVE_REGEX.match(clean) and clean not in cves:
            cves.append(clean)

    def _add_product(val: str) -> None:
        clean = val.strip()
        if clean and len(clean) <= 100:
            if not any(clean.lower() == p.lower() for p in products):
                products.append(clean)

    def _add_target(val: str) -> None:
        clean = val.strip()
        if clean and len(clean) <= 120:
            if not any(clean.lower() == t.lower() for t in targets):
                targets.append(clean)

    actor_feat = _extract_from_features(features_list or [], _add_cve, _add_product, _add_target)
    actor_id = _extract_from_identity(identity_keys or [], _add_cve)
    actor_facts = _extract_from_facts(facts, _add_cve, _add_product, _add_target, evidence_list)

    threat_actor = actor_facts or actor_feat or actor_id
    return threat_actor, targets, cves, products, evidence_list


def _extract_candidate_summary_sentences(facts: list[dict[str, Any]]) -> list[str]:
    candidate_sentences: list[str] = []
    preferred_types = (
        "targeting",
        "summary",
        "description",
        "incident_description",
        "attack",
        "vulnerability",
        "exploit",
        "exploitation",
        "service_outage",
        "incident_count",
        "website_defacement",
        "risk",
        "telemetry",
        "threat",
        "malware",
        "data_breach",
        "leak",
        "affected_banks",
        "impact",
        "service_incident",
        "customer_feedback",
        "outage",
        "incident",
        "error",
        "complaint",
        "issue",
        "observation",
        "service",
    )

    for f in facts:
        ftype = str(f.get("type", "")).lower()
        val = str(f.get("value", "")).strip()
        if not val:
            continue
        if ftype in ("cve", "threat_actor", "actor", "attacker") and len(val.split()) <= 3:
            continue
        if any(pt in ftype for pt in preferred_types) and len(val) >= 20:
            if val not in candidate_sentences:
                candidate_sentences.append(val)

    if not candidate_sentences:
        for f in facts:
            val = str(f.get("value", "")).strip()
            if len(val) >= 30 and len(val.split()) >= 5:
                if val not in candidate_sentences:
                    candidate_sentences.append(val)

    return candidate_sentences


def _build_service_summary(
    rule_label: str,
    targets: list[str],
    products: list[str],
) -> str:
    prod_str = ", ".join(products[:2])
    tgt_str = ", ".join(targets[:2])
    if prod_str and tgt_str:
        return f"Dịch vụ {prod_str} ghi nhận phản ánh {tgt_str}."
    if prod_str:
        return f"Dịch vụ {prod_str} ghi nhận sự cố hoặc phản ánh gián đoạn dịch vụ."
    if tgt_str:
        return f"Ghi nhận phản ánh chất lượng dịch vụ / sự cố liên quan đến {tgt_str}."
    return f"Ghi nhận phản ánh chất lượng dịch vụ MB Bank liên quan đến {rule_label}."


# Alias for backward compatibility with existing tests
_build_sni_summary = _build_service_summary


def _build_fallback_summary(
    rule_label: str,
    threat_actor: str | None,
    targets: list[str],
    cves: list[str],
    products: list[str],
    is_service: bool = False,
    is_sni: bool = False,
) -> str:
    if is_service or is_sni:
        return _build_service_summary(rule_label, targets, products)

    ev_lower = rule_label.lower()
    cve_str = _join_naturally(cves[:2])
    prod_str = _join_naturally(products[:2])
    tgt_str = _join_naturally(targets[:2])

    if cve_str and prod_str:
        if threat_actor:
            target_clause = f" nhằm vào {tgt_str}" if tgt_str else ""
            return f"{threat_actor} đã khai thác các lỗ hổng {cve_str} trên {prod_str}{target_clause}."
        return f"Lỗ hổng mới {cve_str} ảnh hưởng đến {prod_str}."
    if cve_str:
        if threat_actor:
            return f"Lỗ hổng mới {cve_str} bị nhóm {threat_actor} khai thác."
        return f"Phát hiện lỗ hổng bảo mật mới {cve_str}."
    if threat_actor and tgt_str:
        target_info = f" ({prod_str})" if prod_str else ""
        return f"Công ty/Tổ chức {tgt_str}{target_info} bị nhóm {threat_actor} tấn công."
    if threat_actor:
        target_info = f" nhắm vào {prod_str}" if prod_str else ""
        return f"Phát hiện hoạt động tấn công mạng từ nhóm {threat_actor}{target_info}."
    if tgt_str:
        prod_info = f" ({prod_str})" if prod_str else ""
        return f"Ghi nhận sự việc bảo mật nhắm vào {tgt_str}{prod_info}."
    if prod_str:
        if any(k in ev_lower for k in ("outage", "error", "sự cố", "lỗi")):
            return f"Dịch vụ {prod_str} ghi nhận sự cố hoặc phản ánh gián đoạn."
        return f"Ghi nhận sự việc an toàn thông tin liên quan đến {prod_str}."

    return f"Ghi nhận sự việc an toàn thông tin liên quan đến {rule_label}."


def _join_naturally(values: list[str]) -> str:
    if len(values) < 2:
        return "".join(values)
    return ", ".join(values[:-1]) + f" và {values[-1]}"


def _derive_quick_summary(
    rule_label: str,
    facts: list[dict[str, Any]],
    threat_actor: str | None,
    targets: list[str],
    cves: list[str],
    products: list[str],
    is_service: bool = False,
    is_sni: bool = False,
) -> str:
    """Produce 1-2 concise, high-value summary sentences about the incident."""
    candidate_sentences = _extract_candidate_summary_sentences(facts)
    if candidate_sentences:
        first = candidate_sentences[0].rstrip(".")
        if len(first) >= 50:
            summary_text = f"{first}."
        elif len(candidate_sentences) > 1:
            second = candidate_sentences[1].rstrip(".")
            if len(first) + len(second) <= 150:
                summary_text = f"{first}. {second}."
            else:
                summary_text = f"{first}."
        else:
            summary_text = ""
        if summary_text:
            if len(summary_text) > 180:
                summary_text = summary_text[:177].rsplit(" ", 1)[0] + "..."
            return summary_text

    return _build_fallback_summary(
        rule_label,
        threat_actor,
        targets,
        cves,
        products,
        is_service=is_service,
        is_sni=is_sni,
    )


def _query_source_info(cursor: sqlite3.Cursor, inc_id: str) -> tuple[int | None, str | None]:
    msg_id = None
    canon_url = None
    try:
        cursor.execute(
            """
            SELECT message_id, canonical_url
            FROM incident_sources
            WHERE incident_id = ?
            ORDER BY message_id DESC
            LIMIT 1
            """,
            (inc_id,),
        )
        src_row = cursor.fetchone()
        if src_row:
            msg_id = int(src_row[0]) if src_row[0] is not None else None
            canon_url = str(src_row[1]) if src_row[1] else None
    except sqlite3.Error:
        pass

    if msg_id is None:
        try:
            cursor.execute(
                "SELECT message_id FROM observations WHERE incident_id = ? ORDER BY message_id DESC LIMIT 1",
                (inc_id,),
            )
            obs_row = cursor.fetchone()
            if obs_row and obs_row[0] is not None:
                msg_id = int(obs_row[0])
        except sqlite3.Error:
            pass

    return msg_id, canon_url


def _parse_identity_payload(identity_raw: str) -> list[str]:
    if not identity_raw:
        return []
    try:
        parsed = json.loads(identity_raw)
        return [str(item) for item in parsed] if isinstance(parsed, list) else []
    except Exception:
        return []


def _query_observation_features(cursor: sqlite3.Cursor, inc_id: str) -> list[dict[str, Any]]:
    try:
        cursor.execute(
            """
            SELECT features_json
            FROM observations
            WHERE incident_id = ?
            ORDER BY message_id DESC
            """,
            (inc_id,),
        )
        features = []
        for r in cursor.fetchall():
            if r[0]:
                try:
                    data = json.loads(r[0])
                    if isinstance(data, dict):
                        features.append(data)
                except Exception:
                    pass
        return features
    except Exception:
        return []


def _query_canonical_summary(cursor: sqlite3.Cursor, inc_id: str) -> str | None:
    try:
        cursor.execute(
            """
            SELECT audit_json FROM observations
            WHERE incident_id = ?
            ORDER BY message_id DESC
            """,
            (inc_id,),
        )
        for row in cursor.fetchall():
            audit = json.loads(row[0]) if row[0] else {}
            summary = audit.get("canonical_summary") if isinstance(audit, dict) else None
            if isinstance(summary, str) and summary.strip():
                return summary.strip()
    except (sqlite3.Error, json.JSONDecodeError, TypeError):
        pass
    return None


def _connect_sqlite_ro(path: Path) -> sqlite3.Connection | None:
    """Safely open SQLite database in read-only mode, with robust fallback."""
    try:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    except Exception:
        pass
    try:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    except Exception:
        pass
    try:
        return sqlite3.connect(str(path.resolve()))
    except Exception:
        return None


SEVERITY_ORDER: dict[str, int] = {
    "CRITICAL": 0,
    "HIGH": 1,
    "MEDIUM": 2,
    "LOW": 3,
    "INFO": 4,
}


def severity_rank(sev: str) -> int:
    """Return numeric rank for severity sorting (lower is more critical)."""
    return SEVERITY_ORDER.get(sev.strip().upper(), 99)


def _stored_severity(features_list: list[dict[str, Any]]) -> str | None:
    priorities = [
        str(features.get("priority", "")).upper()
        for features in features_list
        if str(features.get("priority", "")).upper() in SEVERITY_ORDER
    ]
    return min(priorities, key=severity_rank) if priorities else None


def _query_matched_rules(cursor: sqlite3.Cursor, incident_id: str) -> tuple[dict[str, str], ...]:
    try:
        rows = cursor.execute(
            """SELECT DISTINCT d.rule_id, d.policy_hash, s.payload_json
               FROM observation_rule_decisions AS d
               LEFT JOIN rule_policy_snapshots AS s ON s.policy_hash = d.policy_hash
               WHERE d.incident_id = ? ORDER BY d.rule_id ASC""", (incident_id,)
        ).fetchall()
    except sqlite3.Error:
        return ()
    result: list[dict[str, str]] = []
    for rule_id, _policy_hash, payload_json in rows:
        description = priority = ""
        try:
            payload = json.loads(payload_json or "{}")
            for rule in payload.get("rules", ()):
                if rule.get("id") == rule_id:
                    description = str(rule.get("description", ""))
                    priority = str(rule.get("priority", ""))
                    break
        except (TypeError, json.JSONDecodeError):
            pass
        result.append({"id": str(rule_id), "description": description, "priority": priority})
    return tuple(result)


def _current_rule_metadata(profile_id: str) -> dict[str, dict[str, str]]:
    try:
        document = tomllib.loads(
            (_DEFAULT_CONFIG_PATH.parent / "profiles" / profile_id / "rules.toml").read_text(
                encoding="utf-8"
            )
        )
        entries = document.get("rules", {}).get("entries", ())
        return {
            str(rule["id"]): {
                "description": str(rule.get("description", "")),
                "priority": str(rule.get("priority", "")),
            }
            for rule in entries
            if isinstance(rule, dict) and rule.get("id")
        }
    except (OSError, tomllib.TOMLDecodeError, AttributeError):
        return {}


def load_incident_cards(
    database_path: Path | None = None,
    source_channel: str | None = None,
    limit: int | None = 50,
    profile_id: str = "mti",
) -> list[IncidentCard]:
    """Safely query incidents and build cards with clickable source links.

    Guaranteed fail-safe: never raises an uncaught exception, returns empty list on error.
    """
    if database_path is None:
        database_path = resolve_profile_database(profile_id)
        if database_path is None:
            state_dir = resolve_state_dir("", os.environ)
            if profile_id != "mti":
                candidate_dbs = [
                    state_dir / profile_id / "mti-state.sqlite",
                    state_dir / f"{profile_id}-state.sqlite",
                ]
                database_path = next(
                    (p for p in candidate_dbs if p.exists()),
                    state_dir / profile_id / "mti-state.sqlite",
                )
            else:
                database_path = state_dir / "mti-state.sqlite"

    if not database_path.exists():
        return []

    if source_channel is None:
        try:
            from ui._lib.profiles_manager import get_profile, resolve_channel_value

            profile_obj = get_profile(profile_id)
            prov_file = _resolve_provider_file(_DEFAULT_CONFIG_PATH.parent, profile_obj)
            if prov_file.exists():
                import tomllib

                prov_data = tomllib.loads(prov_file.read_text(encoding="utf-8"))
                raw_channel = prov_data.get("providers", {}).get("telegram", {}).get("source_channel", "")
                resolved = resolve_channel_value(raw_channel, profile_id)
                if resolved:
                    source_channel = resolved
        except Exception:
            pass

    conn = _connect_sqlite_ro(database_path)
    if not conn:
        return []

    try:
        cursor = conn.cursor()

        query = """
            SELECT incident_id, first_seen_at, last_seen_at,
                   identity_json, current_facts_json,
                   (SELECT COUNT(1) FROM incident_sources WHERE incident_sources.incident_id = incidents.incident_id),
                   (SELECT COUNT(1) FROM incident_revisions WHERE incident_revisions.incident_id = incidents.incident_id)
            FROM incidents
            ORDER BY last_seen_at DESC, incident_id ASC
        """
        if limit is not None:
            query += " LIMIT ?"
            cursor.execute(query, (limit,))
        else:
            cursor.execute(query)
        rows = cursor.fetchall()

        from ui._lib.profiles_manager import get_profile

        profile = get_profile(profile_id)
        is_service = getattr(profile, "is_service_domain", False) or (profile_id == "sni")
        current_rules = _current_rule_metadata(profile_id)
        cards: list[IncidentCard] = []
        for row in rows:
            inc_id = str(row[0])
            first_seen = str(row[1])
            last_seen = str(row[2])
            identity_keys = _parse_identity_payload(str(row[3]))
            facts = _parse_facts_payload(str(row[4]))
            obs_count = int(row[5]) if row[5] is not None else 0
            rev_count = int(row[6]) if row[6] is not None else 0

            obs_features = _query_observation_features(cursor, inc_id)
            matched_rules = _query_matched_rules(cursor, inc_id)
            matched_rules = tuple(
                {
                    "id": rule["id"],
                    "description": rule["description"] or current_rules.get(rule["id"], {}).get("description", ""),
                    "priority": rule["priority"] or current_rules.get(rule["id"], {}).get("priority", ""),
                }
                for rule in matched_rules
            )
            if matched_rules:
                priorities = [
                    rule["priority"].strip().upper()
                    for rule in matched_rules
                    if rule.get("priority") and rule["priority"].strip().upper() in SEVERITY_ORDER
                ]
                severity = min(priorities, key=severity_rank) if priorities else (_stored_severity(obs_features) or "UNKNOWN")
                legacy_rule_trace_missing = False
            else:
                severity = "UNKNOWN"
                legacy_rule_trace_missing = True

            profile_data_map: dict[str, Any] | None = None
            if is_service or profile_id == "sni":
                for feat in obs_features:
                    pdata = feat.get("profile_data")
                    if isinstance(pdata, dict) and pdata:
                        profile_data_map = pdata
                        break

                if profile_data_map is not None:
                    threat_actor = None
                    cves = ()
                    services = [
                        str(f["profile_data"]["service"]).strip()
                        for f in obs_features
                        if isinstance(f.get("profile_data"), dict) and f["profile_data"].get("service")
                    ]
                    products = tuple(dict.fromkeys(s for s in services if s))
                    symptoms = [
                        str(f["profile_data"]["symptom"]).strip()
                        for f in obs_features
                        if isinstance(f.get("profile_data"), dict) and f["profile_data"].get("symptom")
                    ]
                    targets = tuple(dict.fromkeys(s for s in symptoms if s))
                    evidence_list = [
                        str(fact.get("value", "")).strip()
                        for feat in obs_features
                        for fact in feat.get("facts", [])
                        if str(fact.get("value", "")).strip()
                    ]
                else:
                    threat_actor, targets_list, cves_list, products_list, evidence_list = _extract_incident_entities(
                        facts, identity_keys=identity_keys, features_list=obs_features
                    )
                    targets = tuple(targets_list)
                    cves = tuple(cves_list)
                    products = tuple(products_list)
            else:
                threat_actor, targets_list, cves_list, products_list, evidence_list = _extract_incident_entities(
                    facts, identity_keys=identity_keys, features_list=obs_features
                )
                targets = tuple(targets_list)
                cves = tuple(cves_list)
                products = tuple(products_list)

            msg_id, canon_url = _query_source_info(cursor, inc_id)
            direct_url = format_source_url(source_channel, msg_id, canon_url)
            summary = _query_canonical_summary(cursor, inc_id) or _derive_quick_summary(
                ", ".join(rule["id"] for rule in matched_rules) or "incident",
                facts,
                threat_actor,
                list(targets),
                list(cves),
                list(products),
                is_service=is_service,
                is_sni=(profile_id == "sni"),
            )

            cards.append(
                IncidentCard(
                    incident_id=inc_id,
                    matched_rules=matched_rules,
                    severity=severity,
                    first_seen_at=first_seen,
                    last_seen_at=last_seen,
                    observation_count=obs_count,
                    revision_count=rev_count,
                    threat_actor=threat_actor,
                    targets=targets,
                    cves=cves,
                    affected_products=products,
                    evidence_summary=tuple(evidence_list[:5]),
                    source_message_id=msg_id,
                    source_url=direct_url,
                    summary=summary,
                    legacy_rule_trace_missing=legacy_rule_trace_missing,
                    profile_data=profile_data_map,
                )
            )

        # Sort by severity descending: CRITICAL -> HIGH -> MEDIUM -> LOW
        # Stable sort preserves the last_seen_at DESC order within each severity level
        cards.sort(key=lambda c: c.last_seen_at, reverse=True)
        cards.sort(key=lambda c: severity_rank(c.severity))

        conn.close()
        return cards
    except Exception:
        return []


def _inspect_db_metrics(db_file: Path) -> tuple[str, str, int, int]:
    """Retrieve checkpoint, checkpoint_time, total_incidents, total_observations from SQLite."""
    chk, chk_time, total_inc, total_obs = "None", "None", 0, 0
    if not db_file.exists():
        return chk, chk_time, total_inc, total_obs

    conn = _connect_sqlite_ro(db_file)
    if not conn:
        return chk, chk_time, total_inc, total_obs

    try:
        c = conn.cursor()
        try:
            row = c.execute(
                "SELECT message_id, updated_at FROM checkpoint WHERE singleton = 1"
            ).fetchone()
            if row and row[0] is not None:
                from ui._lib.profiles_manager import format_checkpoint_timestamp

                chk = str(row[0])
                if row[1]:
                    chk_time = format_checkpoint_timestamp(str(row[1]))
        except Exception:
            pass
        try:
            row = c.execute("SELECT COUNT(1) FROM incidents").fetchone()
            if row:
                total_inc = int(row[0])
        except Exception:
            pass
        try:
            row = c.execute("SELECT COUNT(1) FROM observations").fetchone()
            if row:
                total_obs = int(row[0])
        except Exception:
            pass
    finally:
        conn.close()

    return chk, chk_time, total_inc, total_obs


def _inspect_state_json_checkpoint(state_json: Path) -> tuple[str, str]:
    """Read checkpoint and timestamp from state.json."""
    if not state_json.exists():
        return "None", "None"
    try:
        from ui._lib.profiles_manager import format_checkpoint_timestamp

        data = json.loads(state_json.read_text(encoding="utf-8"))
        mid = data.get("last_processed_message_id")
        ts = data.get("updated_at")
        chk = str(mid) if mid is not None else "None"
        chk_time = format_checkpoint_timestamp(str(ts)) if ts else "None"
        return chk, chk_time
    except Exception:
        return "None", "None"


def _resolve_provider_file(config_root: Path, profile: Any) -> Path:
    """Dynamically resolve the provider TOML file from profile configuration."""
    if profile:
        pid = getattr(profile, "id", "")
        if pid:
            std_p = config_root / "profiles" / pid / "providers.toml"
            if std_p.exists():
                return std_p
        if getattr(profile, "config_file", ""):
            cfg_p = config_root / profile.config_file
            if cfg_p.exists():
                try:
                    import tomllib

                    cfg_doc = tomllib.loads(cfg_p.read_text(encoding="utf-8"))
                    for inc in cfg_doc.get("includes", []):
                        if "provider" in str(inc):
                            cand1 = Path(cfg_p.parent / str(inc)).resolve()
                            if cand1.exists():
                                return cand1
                            cand2 = Path(config_root / str(inc)).resolve()
                            if cand2.exists():
                                return cand2
                except Exception:
                    pass
    cand_mti = config_root / "profiles" / "mti" / "providers.toml"
    if cand_mti.exists():
        return cand_mti
    return config_root / "providers.toml"


def get_source_and_vendor_status(
    config_root: Path | None = None,
    profile_id: str = "mti",
) -> dict[str, Any]:
    """Extract current info source and vendor telemetry for dashboard cards."""
    if config_root is None:
        config_root = _DEFAULT_CONFIG_PATH.parent

    result: dict[str, Any] = {
        "source_type": "telegram",
        "source_channel": "Not configured",
        "source_checkpoint": "None",
        "source_checkpoint_time": "None",
        "analyzer_vendor": "codex",
        "analyzer_model": "gpt-5.6-luna",
        "analyzer_binary": "",
        "total_incidents": 0,
        "total_observations": 0,
    }

    try:
        import tomllib

        comp_file = config_root / "components.toml"
        if comp_file.exists():
            comp_data = tomllib.loads(comp_file.read_text(encoding="utf-8"))
            components = comp_data.get("components", {})
            result["source_type"] = components.get("source", "telegram")
            result["analyzer_vendor"] = components.get("analyzer", "codex")

        from ui._lib.profiles_manager import get_profile, resolve_channel_value

        profile = get_profile(profile_id)
        prov_file = _resolve_provider_file(config_root, profile)
        if prov_file.exists():
            prov_data = tomllib.loads(prov_file.read_text(encoding="utf-8"))
            providers = prov_data.get("providers", {})
            tg = providers.get("telegram", {})
            raw_channel = tg.get("source_channel", "")
            result["source_channel"] = resolve_channel_value(raw_channel, profile_id)

            codex = providers.get("codex", {})
            result["analyzer_model"] = codex.get("model", "gpt-5.6-luna")
            result["analyzer_binary"] = codex.get("binary", "")

        target_db = resolve_profile_database(profile_id)
        if target_db is None or not target_db.exists():
            state_dir = resolve_state_dir("", os.environ)
            if profile_id != "mti":
                candidate_dbs = [
                    state_dir / profile_id / "mti-state.sqlite",
                    state_dir / f"{profile_id}-state.sqlite",
                ]
                target_db = next(
                    (p for p in candidate_dbs if p.exists()),
                    state_dir / profile_id / "mti-state.sqlite",
                )
            else:
                target_db = state_dir / "mti-state.sqlite"

        chk, chk_time, total_inc, total_obs = _inspect_db_metrics(target_db)
        result["source_checkpoint"] = chk
        result["source_checkpoint_time"] = chk_time
        result["total_incidents"] = total_inc
        result["total_observations"] = total_obs

        # Fallback to state.json if SQLite checkpoint is None
        if result["source_checkpoint"] == "None":
            candidate_jsons = []
            if profile_id != "mti":
                candidate_jsons.extend(
                    [
                        state_dir / profile_id / "state.json",
                        state_dir / f"state_{profile_id}.json",
                    ]
                )
            else:
                candidate_jsons.append(state_dir / "state.json")
            for json_path in candidate_jsons:
                f_chk, f_chk_time = _inspect_state_json_checkpoint(json_path)
                if f_chk != "None":
                    result["source_checkpoint"] = f_chk
                    result["source_checkpoint_time"] = f_chk_time
                    break
    except Exception:
        pass

    return result
