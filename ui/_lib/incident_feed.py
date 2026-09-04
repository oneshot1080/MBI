"""Incident feed and source visualization for MTI admin console."""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ui._lib.config_bundle import resolve_state_dir

_DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "production.toml"


@dataclass(frozen=True, slots=True)
class IncidentCard:
    """Read-only presentation model for an incident and its origin."""

    incident_id: str
    event_type: str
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


def _derive_severity(event_type: str, facts: list[dict[str, Any]]) -> str:
    """Derive severity badge based on facts and event classification."""
    has_critical = False
    has_high = False

    ev_lower = event_type.lower()
    if any(k in ev_lower for k in ("rce", "critical", "zero-day", "root", "bypass")):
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
            k in val for k in ("rce", "remote code execution", "critical", "elevation of privilege")
        ):
            has_critical = True
        elif any(k in val for k in ("high", "exploit in the wild", "active exploitation")):
            has_high = True

    if has_critical:
        return "CRITICAL"
    if has_high or any(k in ev_lower for k in ("vulnerability", "malware", "high")):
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


def _extract_incident_entities(
    facts: list[dict[str, Any]],
) -> tuple[str | None, list[str], list[str], list[str], list[str]]:
    threat_actor: str | None = None
    targets: list[str] = []
    cves: list[str] = []
    products: list[str] = []
    evidence_list: list[str] = []

    for f in facts:
        ftype = str(f.get("type", "")).lower()
        val = str(f.get("value", ""))
        ev_items = f.get("evidence", [])
        if isinstance(ev_items, list):
            evidence_list.extend(str(e) for e in ev_items if e)

        if ftype in ("threat_actor", "actor", "attacker") and not threat_actor and val:
            threat_actor = val
        elif ftype in ("target", "victim", "sector") and val and val not in targets:
            targets.append(val)
        elif ftype in ("cve", "vulnerability_id") and val and val not in cves:
            cves.append(val)
        elif ftype in ("product", "vendor", "platform") and val and val not in products:
            products.append(val)

    return threat_actor, targets, cves, products, evidence_list


def _query_source_info(cursor: sqlite3.Cursor, inc_id: str) -> tuple[int | None, str | None]:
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
    msg_id = int(src_row[0]) if src_row else None
    canon_url = str(src_row[1]) if src_row and src_row[1] else None
    return msg_id, canon_url


def load_incident_cards(
    database_path: Path | None = None,
    source_channel: str | None = None,
    limit: int = 50,
) -> list[IncidentCard]:
    """Safely query incidents and build cards with clickable source links.

    Guaranteed fail-safe: never raises an uncaught exception, returns empty list on error.
    """
    if database_path is None:
        state_dir = resolve_state_dir("", os.environ)
        database_path = state_dir / "mti-state.sqlite"

    if not database_path.exists():
        return []

    try:
        conn = sqlite3.connect(f"file:{database_path.resolve()}?mode=ro", uri=True)
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT incident_id, event_type, first_seen_at, last_seen_at,
                   identity_json, current_facts_json,
                   (SELECT COUNT(1) FROM observations WHERE observations.incident_id = incidents.incident_id),
                   (SELECT COUNT(1) FROM incident_revisions WHERE incident_revisions.incident_id = incidents.incident_id)
            FROM incidents
            ORDER BY last_seen_at DESC, incident_id ASC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cursor.fetchall()

        cards: list[IncidentCard] = []
        for row in rows:
            inc_id = str(row[0])
            event_type = str(row[1])
            first_seen = str(row[2])
            last_seen = str(row[3])
            facts = _parse_facts_payload(str(row[5]))
            obs_count = int(row[6]) if row[6] is not None else 0
            rev_count = int(row[7]) if row[7] is not None else 0

            threat_actor, targets, cves, products, evidence_list = _extract_incident_entities(facts)
            msg_id, canon_url = _query_source_info(cursor, inc_id)
            direct_url = format_source_url(source_channel, msg_id, canon_url)
            severity = _derive_severity(event_type, facts)

            cards.append(
                IncidentCard(
                    incident_id=inc_id,
                    event_type=event_type,
                    severity=severity,
                    first_seen_at=first_seen,
                    last_seen_at=last_seen,
                    observation_count=obs_count,
                    revision_count=rev_count,
                    threat_actor=threat_actor,
                    targets=tuple(targets),
                    cves=tuple(cves),
                    affected_products=tuple(products),
                    evidence_summary=tuple(evidence_list[:5]),
                    source_message_id=msg_id,
                    source_url=direct_url,
                )
            )

        conn.close()
        return cards
    except Exception:
        return []


def get_source_and_vendor_status(config_root: Path | None = None) -> dict[str, Any]:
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

        prov_file = config_root / "providers.toml"
        if prov_file.exists():
            prov_data = tomllib.loads(prov_file.read_text(encoding="utf-8"))
            providers = prov_data.get("providers", {})
            tg = providers.get("telegram", {})
            raw_channel = tg.get("source_channel", "")
            if raw_channel.startswith("${") and raw_channel.endswith("}"):
                env_key = raw_channel[2:-1]
                result["source_channel"] = os.environ.get(env_key, raw_channel)
            else:
                result["source_channel"] = raw_channel or "Configured"

            codex = providers.get("codex", {})
            result["analyzer_model"] = codex.get("model", "gpt-5.6-luna")
            result["analyzer_binary"] = codex.get("binary", "")

        state_dir = resolve_state_dir("", os.environ)
        db_file = state_dir / "mti-state.sqlite"
        if db_file.exists():
            conn = sqlite3.connect(f"file:{db_file.resolve()}?mode=ro", uri=True)
            c = conn.cursor()
            try:
                row = c.execute(
                    "SELECT message_id, updated_at FROM checkpoint WHERE singleton = 1"
                ).fetchone()
                if row:
                    result["source_checkpoint"] = str(row[0])
                    result["source_checkpoint_time"] = str(row[1])
            except Exception:
                pass
            try:
                row = c.execute("SELECT COUNT(1) FROM incidents").fetchone()
                if row:
                    result["total_incidents"] = int(row[0])
            except Exception:
                pass
            try:
                row = c.execute("SELECT COUNT(1) FROM observations").fetchone()
                if row:
                    result["total_observations"] = int(row[0])
            except Exception:
                pass
            conn.close()
    except Exception:
        pass

    return result
