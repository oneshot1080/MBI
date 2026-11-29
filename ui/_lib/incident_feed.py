"""Incident feed and source visualization for MTI admin console."""

from __future__ import annotations

import json
import os
import sqlite3
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mbi.domain.incident_summary import (
    _build_fallback_summary,
    _build_sni_summary,
    _clean_product_name,
    _derive_quick_summary,
    _extract_incident_entities,
    _is_invalid_product_name,
    build_fallback_summary,
    clean_product_name,
    combine_incident_summaries,
    derive_quick_summary,
    extract_incident_entities,
    extract_llm_summary,
    is_invalid_product_name,
)
from ui._lib.config_bundle import resolve_profile_database, resolve_state_dir

__all__ = [
    "IncidentCard",
    "load_incident_cards",
    "severity_rank",
    "format_source_url",
    "get_source_and_vendor_status",
    "_current_rule_metadata",
    "_query_observation_features",
    "_derive_quick_summary",
    "_build_fallback_summary",
    "_extract_incident_entities",
    "_clean_product_name",
    "_is_invalid_product_name",
    "_build_sni_summary",
    "derive_quick_summary",
    "build_fallback_summary",
    "extract_incident_entities",
    "clean_product_name",
    "is_invalid_product_name",
]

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
    malware: tuple[str, ...] = ()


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


def _query_canonical_summary(
    cursor: sqlite3.Cursor,
    inc_id: str,
    entities: list[str] | None = None,
) -> str | None:
    try:
        cursor.execute(
            """
            SELECT audit_json, features_json FROM observations
            WHERE incident_id = ?
            ORDER BY message_id DESC
            """,
            (inc_id,),
        )
        summaries: list[str] = []
        for row in cursor.fetchall():
            audit = json.loads(row[0]) if row[0] else {}
            summary = audit.get("canonical_summary") if isinstance(audit, dict) else None
            if not (isinstance(summary, str) and summary.strip()) and row[1]:
                features = json.loads(row[1]) if row[1] else {}
                summary = features.get("summary") if isinstance(features, dict) else None
            if isinstance(summary, str) and summary.strip():
                summaries.append(summary.strip())
        return combine_incident_summaries(summaries, entities)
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


_LEGACY_MTI_RULE_PRIORITIES: dict[str, str] = {
    "rce-lpe-vulnerability": "critical",
    "banking-technology-exposure": "critical",
    "microsoft-patch-tuesday": "critical",
    "exploited-in-the-wild": "critical",
    "zero-day": "critical",
    "popular-products": "high",
    "asia-malware": "high",
    "technology-vendor-exposure": "high",
    "software-supply-chain": "high",
    "vendor-security-advisory": "high",
    "android-banking-malware": "high",
    "novel-malware": "high",
    "major-cyber-intrusion": "high",
}


def _current_rule_metadata(profile_id: str) -> dict[str, dict[str, str]]:
    meta: dict[str, dict[str, str]] = {}
    if profile_id == "mti":
        meta.update({
            rid: {"description": "", "priority": prio}
            for rid, prio in _LEGACY_MTI_RULE_PRIORITIES.items()
        })
    try:
        document = tomllib.loads(
            (_DEFAULT_CONFIG_PATH.parent / "profiles" / profile_id / "rules.toml").read_text(
                encoding="utf-8"
            )
        )
        entries = document.get("rules", {}).get("entries", ())
        for rule in entries:
            if isinstance(rule, dict) and rule.get("id"):
                meta[str(rule["id"])] = {
                    "description": str(rule.get("description", "")),
                    "priority": str(rule.get("priority", "")),
                }
        return meta
    except (OSError, tomllib.TOMLDecodeError, AttributeError):
        return meta


def load_incident_cards(  # noqa: C901
    database_path: Path | None = None,
    source_channel: str | None = None,
    limit: int | None = 50,
    incident_ids: tuple[str, ...] | None = None,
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
                    state_dir / profile_id / "state.sqlite",
                    state_dir / profile_id / f"{profile_id}-state.sqlite",
                    state_dir / f"{profile_id}-state.sqlite",
                ]
                database_path = next(
                    (p for p in candidate_dbs if p.exists()),
                    state_dir / profile_id / "state.sqlite",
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
        """
        params: list[Any] = []
        if incident_ids is not None:
            if not incident_ids:
                return []
            query += " WHERE incident_id IN (" + ",".join("?" for _ in incident_ids) + ")"
            params.extend(incident_ids)
        query += " ORDER BY last_seen_at DESC, incident_id ASC"
        if limit is not None:
            query += " LIMIT ?"
            cursor.execute(query, (*params, limit))
        else:
            cursor.execute(query, params)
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
                    malware = ()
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
                    threat_actor, targets_list, cves_list, products_list, evidence_list, malware_list = _extract_incident_entities(
                        facts, identity_keys=identity_keys, features_list=obs_features
                    )
                    targets = tuple(targets_list)
                    cves = tuple(cves_list)
                    products = tuple(products_list)
                    malware = tuple(malware_list)
            else:
                threat_actor, targets_list, cves_list, products_list, evidence_list, malware_list = _extract_incident_entities(
                    facts, identity_keys=identity_keys, features_list=obs_features
                )
                targets = tuple(targets_list)
                cves = tuple(cves_list)
                products = tuple(products_list)
                malware = tuple(malware_list)

            msg_id, canon_url = _query_source_info(cursor, inc_id)
            direct_url = format_source_url(source_channel, msg_id, canon_url)
            summary_entities = [
                *( [threat_actor] if threat_actor else [] ),
                *cves,
                *products,
                *malware,
                *targets,
            ]
            summary = _query_canonical_summary(cursor, inc_id, summary_entities) or _derive_quick_summary(
                ", ".join(rule["id"] for rule in matched_rules) or "incident",
                facts,
                threat_actor,
                list(targets),
                list(cves),
                list(products),
                is_service=is_service,
                is_sni=(profile_id == "sni"),
                malware=list(malware),
                llm_summary=extract_llm_summary(obs_features),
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
                    malware=malware,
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
            for fname in ("profile.toml", "providers.toml"):
                cand = config_root / "profiles" / pid / fname
                if cand.exists() and (fname != "profile.toml" or "[providers" in cand.read_text(encoding="utf-8")):
                    return cand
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
    for cand_mti in (
        config_root / "profiles" / "mti" / "profile.toml",
        config_root / "profiles" / "mti" / "providers.toml",
    ):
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
        "analyzer_vendor": "api",
        "analyzer_model": "deepseek-v4.1-flash",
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
            result["analyzer_vendor"] = components.get("analyzer", "api")

        from ui._lib.profiles_manager import get_profile, resolve_channel_value

        profile = get_profile(profile_id)
        prov_file = _resolve_provider_file(config_root, profile)
        if prov_file.exists():
            prov_data = tomllib.loads(prov_file.read_text(encoding="utf-8"))
            providers = prov_data.get("providers", {})
            tg = providers.get("telegram", {})
            raw_channel = tg.get("source_channel", "")
            result["source_channel"] = resolve_channel_value(raw_channel, profile_id)

            from mbi.composition.builtins import resolve_analyzer_metadata

            meta = resolve_analyzer_metadata(result.get("analyzer_vendor", ""), providers)
            result["analyzer_model"] = meta["model"]
            result["analyzer_binary"] = meta["binary"]

        target_db = resolve_profile_database(profile_id)
        if target_db is None or not target_db.exists():
            state_dir = resolve_state_dir("", os.environ)
            candidate_dbs = [
                state_dir / profile_id / "state.sqlite",
                state_dir / profile_id / f"{profile_id}-state.sqlite",
                state_dir / f"{profile_id}-state.sqlite",
            ]
            if profile_id == "mti":
                candidate_dbs.extend([
                    state_dir / "mti" / "state.sqlite",
                    state_dir / "mti-state.sqlite",
                ])
            target_db = next(
                (p for p in candidate_dbs if p.exists()),
                state_dir / profile_id / "state.sqlite",
            )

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
