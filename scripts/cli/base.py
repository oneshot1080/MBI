#!/usr/bin/env python3
"""Unified Agent Ops & Management CLI Tool for MBI Intelligence System.

Enables AI Agents (and operators) to inspect database state, monitor health,
scan for provider classification errors / duplicate incidents, execute domain-safe
merges, purge false-positive roundup reports, and manage checkpoints.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

# Ensure stdout handles UTF-8
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mbi.adapters.analysis.semantic_matcher import (  # noqa: E402
    TFIDFVectorEncoder,
    cosine_similarity,
)
from mbi.adapters.state.incident_management import (  # noqa: E402
    _load_incidents_meta,
    auto_merge_eligible_uncertain,
    compute_eligible_merge_plans,
    create_safety_backup,
    get_incident_detail,
    get_profile_db_path,
    merge_incidents,
    promote_observation,
    prune_non_security_uncertain_noise,
    scan_uncertain_observations,
)

_CVE_PATTERN = re.compile(r"CVE-\d{4}-\d+", re.IGNORECASE)



def output_result(data: dict[str, Any], as_json: bool = False, title: str | None = None) -> None:
    """Format and print output as JSON or markdown-like text."""
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    if title:
        print(f"\n=== {title} ===")
    status = data.get("status", "ok")
    profile = data.get("profile", "")
    if profile:
        print(f"Profile: {profile.upper()} | Status: {status.upper()}")

    for k, v in data.items():
        if k in ("status", "profile", "timestamp"):
            continue
        if isinstance(v, list):
            print(f"\n* {k.replace('_', ' ').title()} ({len(v)}):")
            for item in v:
                if isinstance(item, dict):
                    line = ", ".join(f"{ik}: {iv}" for ik, iv in list(item.items())[:5])
                    print(f"  - {line}")
                else:
                    print(f"  - {item}")
        elif isinstance(v, dict):
            print(f"\n* {k.replace('_', ' ').title()}:")
            for ik, iv in v.items():
                print(f"    {ik}: {iv}")
        else:
            print(f"{k}: {v}")

def _update_incident_semantic_vector(
    db_path: Path, incident_id: str, encoder: TFIDFVectorEncoder | None = None
) -> None:
    if encoder is None:
        encoder = TFIDFVectorEncoder()
    conn = sqlite3.connect(db_path)
    try:
        c = conn.cursor()
        row = c.execute(
            "SELECT identity_json, current_facts_json FROM incidents WHERE incident_id = ?",
            (incident_id,),
        ).fetchone()
        if not row:
            return
        idents = json.loads(row[0]) if row[0] else []
        facts = json.loads(row[1]) if row[1] else []
        full_text = " ".join(
            [str(x) for x in idents]
            + [str(f.get("value", "")) for f in facts if isinstance(f, dict)]
        )
        vec = encoder.encode(full_text)
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        c.execute(
            """
            INSERT INTO incident_semantic_vectors(incident_id, text_content, vector_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(incident_id) DO UPDATE SET
                text_content = excluded.text_content,
                vector_json = excluded.vector_json,
                updated_at = excluded.updated_at
            """,
            (incident_id, full_text[:1000], json.dumps(vec), now_iso),
        )
        conn.commit()
    finally:
        conn.close()

def _execute_batch_merge(
    db_path: Path, plans: list[dict[str, Any]], profile: str
) -> dict[str, Any]:
    backup_path = create_safety_backup(db_path, tag="batch_merge")
    executed_merges: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    encoder = TFIDFVectorEncoder()

    for p in plans:
        c_id = p["canonical"]
        m_ids = p["merges"]
        try:
            res = merge_incidents(db_path, canonical_id=c_id, merge_ids=m_ids)
            executed_merges.append({
                "canonical": c_id,
                "merged_ids": m_ids,
                "cves": p["cves"],
                "details": res,
            })
            _update_incident_semantic_vector(db_path, c_id, encoder=encoder)
        except Exception as exc:
            errors.append({"canonical": c_id, "merges": m_ids, "error": str(exc)})

    conn = sqlite3.connect(db_path)
    try:
        c = conn.cursor()
        fk_check = c.execute("PRAGMA foreign_key_check").fetchall()
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        total_inc = c.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    finally:
        conn.close()

    return {
        "status": "success" if not errors else "partial_success",
        "action": "batch_merge_executed",
        "profile": profile,
        "backup_created": str(backup_path),
        "total_plans_executed": len(executed_merges),
        "total_duplicates_merged": sum(len(x["merged_ids"]) for x in executed_merges),
        "errors_count": len(errors),
        "errors": errors,
        "foreign_key_errors": len(fk_check),
        "integrity_check": integrity,
        "total_incidents_remaining": total_inc,
        "executed_plans": executed_merges,
    }

def _scan_clusters_by_similarity(
    incidents_meta: dict[str, dict[str, Any]], threshold: float
) -> list[dict[str, Any]]:
    encoder = TFIDFVectorEncoder()
    vectors: dict[str, list[float]] = {}
    cve_to_ids: dict[str, list[str]] = {}

    for inc_id, meta in incidents_meta.items():
        vectors[inc_id] = encoder.encode(meta["text"])
        for cve in meta["cves"]:
            cve_to_ids.setdefault(cve, []).append(inc_id)

    clusters: list[dict[str, Any]] = []
    clustered_ids: set[str] = set()

    for cve, ids in sorted(cve_to_ids.items()):
        unique_ids = [i for i in ids if i in incidents_meta]
        if len(unique_ids) > 1:
            canonical = max(
                unique_ids,
                key=lambda i: (incidents_meta[i]["obs_count"], -len(incidents_meta[i]["first_seen"])),
            )
            merge_ids = [i for i in unique_ids if i != canonical]
            clusters.append({
                "type": "cve_overlap",
                "cve": cve,
                "canonical_id": canonical,
                "merge_ids": merge_ids,
                "canonical_identities": incidents_meta[canonical]["identities"],
                "merge_identities": [incidents_meta[m]["identities"] for m in merge_ids],
                "score": 1.0,
                "reason": f"Shared identical {cve}",
            })
            clustered_ids.update(unique_ids)

    inc_ids_list = list(incidents_meta.keys())
    for i in range(len(inc_ids_list)):
        id_a = inc_ids_list[i]
        for j in range(i + 1, len(inc_ids_list)):
            id_b = inc_ids_list[j]
            if id_a in clustered_ids and id_b in clustered_ids:
                continue
            sim = cosine_similarity(vectors[id_a], vectors[id_b])
            if sim >= threshold:
                canonical = (
                    id_a if incidents_meta[id_a]["obs_count"] >= incidents_meta[id_b]["obs_count"] else id_b
                )
                merge_id = id_b if canonical == id_a else id_a
                clusters.append({
                    "type": "semantic_similarity",
                    "cve": None,
                    "canonical_id": canonical,
                    "merge_ids": [merge_id],
                    "canonical_identities": incidents_meta[canonical]["identities"],
                    "merge_identities": [incidents_meta[merge_id]["identities"]],
                    "score": round(sim, 3),
                    "reason": f"High semantic similarity ({sim:.2f})",
                })

    return clusters

def _get_telegram_notifier(profile: str = "mti") -> Any:
    from mbi.adapters.publishing.telegram import TelegramNotifierConfig

    env_file = PROJECT_ROOT / ".env"
    env_vars = dict(os.environ)
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env_vars.setdefault(k.strip(), v.strip())

    env_prefix = profile.upper().replace("-", "_")
    bot_token = env_vars.get(f"{env_prefix}_BOT_TOKEN")
    chat_id = env_vars.get(f"{env_prefix}_DESTINATION_CHAT")
    if not (bot_token and chat_id):
        raise ValueError(f"Missing {env_prefix}_BOT_TOKEN or {env_prefix}_DESTINATION_CHAT in environment")

    return TelegramNotifierConfig(bot_token=bot_token, destination_chat=chat_id)

def _resolve_profile_session_file(profile_id: str) -> Path:
    candidates = [
        PROJECT_ROOT / "data" / profile_id / "telegram.session",
        PROJECT_ROOT / "data" / "sni" / "telegram.session",
        PROJECT_ROOT / "data" / "mti" / "telegram.session",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"No Telegram session file found for profile '{profile_id}' or fallback profiles"
    )

__all__ = [
    "Any",
    "PROJECT_ROOT",
    "Path",
    "TFIDFVectorEncoder",
    "UTC",
    "_CVE_PATTERN",
    "_execute_batch_merge",
    "_get_telegram_notifier",
    "_load_incidents_meta",
    "_resolve_profile_session_file",
    "_scan_clusters_by_similarity",
    "_update_incident_semantic_vector",
    "annotations",
    "argparse",
    "auto_merge_eligible_uncertain",
    "compute_eligible_merge_plans",
    "cosine_similarity",
    "create_safety_backup",
    "datetime",
    "get_incident_detail",
    "get_profile_db_path",
    "json",
    "merge_incidents",
    "os",
    "output_result",
    "promote_observation",
    "prune_non_security_uncertain_noise",
    "re",
    "scan_uncertain_observations",
    "sqlite3",
    "sys",
    "timedelta",
    "urllib",
]
