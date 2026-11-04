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
import shutil
import sqlite3
import sys
import tomllib
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

# Ensure stdout handles UTF-8 on Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mbi.adapters.analysis.semantic_matcher import (  # noqa: E402
    TFIDFVectorEncoder,
    cosine_similarity,
)
from mbi.adapters.state.incident_management import (  # noqa: E402
    get_incident_detail,
    merge_incidents,
    promote_observation,
    scan_uncertain_observations,
)

_CVE_PATTERN = re.compile(r"CVE-\d{4}-\d+", re.IGNORECASE)


def get_profile_db_path(profile: str = "mti") -> Path:
    """Resolve database path from profile runtime.toml or fallback default."""
    rt_file = PROJECT_ROOT / f"config/profiles/{profile}/runtime.toml"
    if rt_file.is_file():
        try:
            data = tomllib.loads(rt_file.read_text(encoding="utf-8"))
            db_val = data.get("runtime", {}).get("database")
            if db_val:
                candidate = Path(db_val)
                if candidate.is_absolute():
                    return candidate
                return PROJECT_ROOT / candidate
        except Exception:
            pass
    std = PROJECT_ROOT / f"data/{profile}/state.sqlite"
    if std.is_file():
        return std
    legacy = PROJECT_ROOT / f"data/{profile}/{profile}-state.sqlite"
    if legacy.is_file():
        return legacy
    return std


def create_safety_backup(db_path: Path, tag: str = "ops") -> Path:
    """Create a timestamped safety backup before destructive operations."""
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"{db_path.name}.bak_{tag}_{timestamp}"
    
    # Use SQLite online backup API for active WAL consistency
    src_conn = sqlite3.connect(db_path)
    dst_conn = sqlite3.connect(backup_path)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return backup_path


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


# ---------------------------------------------------------------------------
# 1. Health Command
# ---------------------------------------------------------------------------
def cmd_health(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    health_data: dict[str, Any] = {
        "status": "ok",
        "profile": args.profile,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "database": {
            "path": str(db_path),
            "exists": db_path.exists(),
        },
        "api": {},
        "pipeline": {},
        "tools": {},
    }

    # 1. Check API
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:8501/api/telemetry?profile_id={args.profile}",
            headers={"User-Agent": "MBI-AgentOps/1.0"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            health_data["api"]["reachable"] = True
            health_data["api"]["telemetry"] = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        health_data["api"]["reachable"] = False
        health_data["api"]["error"] = str(e)

    # 2. Check Database
    if db_path.exists():
        health_data["database"]["size_bytes"] = db_path.stat().st_size
        health_data["database"]["size_mb"] = round(db_path.stat().st_size / (1024 * 1024), 2)
        try:
            conn = sqlite3.connect(db_path)
            c = conn.cursor()
            jm = c.execute("PRAGMA journal_mode").fetchone()[0]
            health_data["database"]["journal_mode"] = jm
            
            # Counts
            tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            counts: dict[str, int] = {}
            for tbl in ("incidents", "observations", "delivery_outbox", "runs"):
                if tbl in tables:
                    counts[tbl] = c.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            health_data["database"]["table_counts"] = counts

            # Checkpoint & Lag
            max_msg = c.execute("SELECT MAX(message_id) FROM observations").fetchone()[0] or 0
            cp_row = c.execute("SELECT message_id, updated_at FROM checkpoint LIMIT 1").fetchone()
            last_cp = cp_row[0] if cp_row else 0
            cp_time = cp_row[1] if cp_row else None

            lag = max(0, max_msg - last_cp)
            health_data["pipeline"] = {
                "max_observed_message_id": max_msg,
                "last_processed_message_id": last_cp,
                "checkpoint_updated_at": cp_time,
                "lag_messages": lag,
                "is_up_to_date": lag == 0,
            }
            conn.close()
        except Exception as e:
            health_data["database"]["error"] = str(e)
            health_data["status"] = "degraded"

    # 3. Check Providers Tools
    health_data["tools"] = {
        "agy": bool(shutil.which("agy")),
        "codex": bool(shutil.which("codex")),
        "opencode": bool(shutil.which("opencode")),
    }

    output_result(health_data, as_json=args.json, title="MBI SYSTEM HEALTH STATUS")


# ---------------------------------------------------------------------------
# 2. Inspect Command
# ---------------------------------------------------------------------------
def cmd_inspect(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    # A. Inspect single incident in depth
    if args.incident_id:
        detail = get_incident_detail(db_path, args.incident_id)
        if not detail:
            output_result({"status": "error", "message": f"Incident {args.incident_id} not found"}, as_json=args.json)
            return
        output_result({"status": "ok", "profile": args.profile, "incident": detail}, as_json=args.json, title=f"INCIDENT DETAIL: {args.incident_id}")
        return

    conn = sqlite3.connect(db_path)
    c = conn.cursor()

    # B. Inspect observations
    if args.observations:
        query = "SELECT message_id, incident_id, decision, audit_json FROM observations"
        params: list[Any] = []
        conds = []
        if args.decision:
            conds.append("decision = ?")
            params.append(args.decision)
        if args.message_id:
            conds.append("message_id = ?")
            params.append(args.message_id)
        if conds:
            query += " WHERE " + " AND ".join(conds)
        query += " ORDER BY message_id DESC LIMIT ?"
        params.append(args.limit)

        rows = c.execute(query, params).fetchall()
        obs_list = []
        for r in rows:
            audit = json.loads(r[3]) if r[3] else {}
            obs_list.append({
                "message_id": r[0],
                "incident_id": r[1],
                "decision": r[2],
                "reason_codes": audit.get("reason_codes", []),
                "summary": audit.get("canonical_summary", "")[:120],
            })
        conn.close()
        output_result({"status": "ok", "profile": args.profile, "count": len(obs_list), "observations": obs_list}, as_json=args.json, title="RECENT OBSERVATIONS")
        return

    # C. Inspect incidents list
    query = """
        SELECT i.incident_id, i.first_seen_at, i.last_seen_at, i.identity_json, i.current_facts_json,
               COUNT(o.message_id) as obs_count
        FROM incidents i
        LEFT JOIN observations o ON i.incident_id = o.incident_id
    """
    conds = []
    params = []
    hours = getattr(args, "hours", 0) or (getattr(args, "days", 0) * 24)
    if hours > 0:
        cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
        conds.append("(i.last_seen_at >= ? OR i.first_seen_at >= ?)")
        params.extend([cutoff, cutoff])
    if args.cve:
        conds.append("(i.identity_json LIKE ? OR i.current_facts_json LIKE ?)")
        params.extend([f"%{args.cve}%", f"%{args.cve}%"])
    if args.search:
        conds.append("(i.identity_json LIKE ? OR i.current_facts_json LIKE ?)")
        params.extend([f"%{args.search}%", f"%{args.search}%"])
    if conds:
        query += " WHERE " + " AND ".join(conds)
    
    limit = args.limit if (not hours or args.limit != 10) else 500
    query += " GROUP BY i.incident_id ORDER BY i.last_seen_at DESC LIMIT ?"
    params.append(limit)

    rows = c.execute(query, params).fetchall()
    inc_list = []
    for r in rows:
        idents = json.loads(r[3]) if r[3] else []
        facts = json.loads(r[4]) if r[4] else []
        fact_summary = "; ".join(f"{f.get('type')}: {f.get('value')}" for f in facts if isinstance(f, dict))[:150]
        inc_list.append({
            "incident_id": r[0],
            "first_seen_at": r[1],
            "last_seen_at": r[2],
            "identities": idents,
            "observations_count": r[5],
            "facts_preview": fact_summary,
        })
    conn.close()

    output_result({"status": "ok", "profile": args.profile, "count": len(inc_list), "incidents": inc_list}, as_json=args.json, title="INCIDENTS LIST")


# ---------------------------------------------------------------------------
# 3. Scan Duplicates Command
# ---------------------------------------------------------------------------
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


def _load_incidents_meta(
    conn: sqlite3.Connection, hours: int = 0
) -> dict[str, dict[str, Any]]:
    c = conn.cursor()
    query = """
        SELECT i.incident_id, i.first_seen_at, i.last_seen_at, i.identity_json, i.current_facts_json,
               COUNT(o.message_id) as obs_count
        FROM incidents i
        LEFT JOIN observations o ON i.incident_id = o.incident_id
    """
    params: list[Any] = []
    if hours > 0:
        cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
        query += " WHERE i.last_seen_at >= ?"
        params.append(cutoff)
    query += " GROUP BY i.incident_id ORDER BY i.first_seen_at ASC"

    rows = c.execute(query, params).fetchall()
    incidents_meta: dict[str, dict[str, Any]] = {}
    for inc_id, first_seen, last_seen, id_json, facts_json, obs_count in rows:
        idents = json.loads(id_json) if id_json else []
        facts = json.loads(facts_json) if facts_json else []
        full_text = " ".join(
            [str(x) for x in idents]
            + [str(f.get("value", "")) for f in facts if isinstance(f, dict)]
        )
        cves = sorted(set(m.upper() for m in _CVE_PATTERN.findall(full_text)))
        incidents_meta[inc_id] = {
            "incident_id": inc_id,
            "first_seen": first_seen,
            "last_seen": last_seen,
            "identities": idents,
            "cves": cves,
            "obs_count": obs_count,
            "text": full_text,
        }
    return incidents_meta


def _cluster_by_cve(
    incidents_meta: dict[str, dict[str, Any]],
    union_fn: Callable[[str, str], None],
) -> None:
    cve_to_ids: dict[str, set[str]] = defaultdict(set)
    for inc_id, meta in incidents_meta.items():
        if 0 < len(meta["cves"]) <= 4:
            for cve in meta["cves"]:
                cve_to_ids[cve].add(inc_id)

    for cve, ids in cve_to_ids.items():
        if len(ids) > 1:
            id_list = sorted(ids)
            for idx in range(1, len(id_list)):
                union_fn(id_list[0], id_list[idx])


def _cluster_by_ttl_and_campaigns(
    conn: sqlite3.Connection,
    incidents_meta: dict[str, dict[str, Any]],
    union_fn: Callable[[str, str], None],
) -> None:
    c = conn.cursor()
    ttl_rows = c.execute("""
        SELECT message_id, incident_id, audit_json
        FROM observations
        WHERE audit_json LIKE '%ttl_expired%' AND incident_id IS NOT NULL
    """).fetchall()

    for mid, inc_id, audit_raw in ttl_rows:
        if inc_id not in incidents_meta:
            continue
        audit = json.loads(audit_raw) if audit_raw else {}
        cands = [cand for cand in audit.get("candidate_ids", []) if cand in incidents_meta]
        if len(cands) == 1:
            cand_id = cands[0]
            if len(incidents_meta[inc_id]["cves"]) <= 4 and len(incidents_meta[cand_id]["cves"]) <= 4:
                union_fn(inc_id, cand_id)

    teams_adcs = [
        inc_id for inc_id, meta in incidents_meta.items()
        if any("teams" in str(x).lower() for x in meta["identities"])
        and any("ad cs" in str(x).lower() or "certificate services" in str(x).lower() for x in meta["identities"])
    ]
    if len(teams_adcs) > 1:
        for idx in range(1, len(teams_adcs)):
            union_fn(teams_adcs[0], teams_adcs[idx])


def compute_eligible_merge_plans(
    db_path: Path,
    hours: int = 0,
    threshold: float = 0.72,
) -> list[dict[str, Any]]:
    conn = sqlite3.connect(db_path)
    try:
        incidents_meta = _load_incidents_meta(conn, hours=hours)
        parent = {inc_id: inc_id for inc_id in incidents_meta}

        def find(i: str) -> str:
            if parent[i] == i:
                return i
            parent[i] = find(parent[i])
            return parent[i]

        def union(i: str, j: str) -> None:
            root_i = find(i)
            root_j = find(j)
            if root_i != root_j:
                parent[root_i] = root_j

        _cluster_by_cve(incidents_meta, union)
        _cluster_by_ttl_and_campaigns(conn, incidents_meta, union)
    finally:
        conn.close()

    groups: dict[str, list[str]] = defaultdict(list)
    for inc_id in incidents_meta:
        root = find(inc_id)
        groups[root].append(inc_id)

    merge_plans: list[dict[str, Any]] = []
    for root, members in groups.items():
        if len(members) > 1:
            canonical = max(
                members,
                key=lambda m: (incidents_meta[m]["obs_count"], -len(incidents_meta[m]["first_seen"])),
            )
            merges = [m for m in members if m != canonical]
            merge_plans.append({
                "canonical": canonical,
                "merges": merges,
                "cves": sorted(set(cve for m in members for cve in incidents_meta[m]["cves"])),
                "identities": list(
                    dict.fromkeys(ident for m in members for ident in incidents_meta[m]["identities"])
                ),
                "member_count": len(members),
            })

    return merge_plans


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


def cmd_scan_duplicates(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    if getattr(args, "merge_eligible", False):
        plans = compute_eligible_merge_plans(db_path, hours=args.hours, threshold=args.threshold)
        total_merges = sum(len(p["merges"]) for p in plans)

        if not args.execute:
            output_result({
                "mode": "DRY_RUN (pass --execute to apply batch merge)",
                "profile": args.profile,
                "total_merge_plans": len(plans),
                "total_duplicates_to_merge": total_merges,
                "plans": plans,
            }, as_json=args.json, title="ELIGIBLE DUPLICATES BATCH MERGE PREVIEW (DRY-RUN)")
            return

        result = _execute_batch_merge(db_path, plans, args.profile)
        output_result(result, as_json=args.json, title="BATCH DUPLICATES MERGE COMPLETED")
        return

    conn = sqlite3.connect(db_path)
    try:
        incidents_meta = _load_incidents_meta(conn, hours=args.hours)
    finally:
        conn.close()

    clusters = _scan_clusters_by_similarity(incidents_meta, threshold=float(args.threshold))
    output_result({
        "status": "ok",
        "profile": args.profile,
        "scanned_incidents": len(incidents_meta),
        "duplicate_clusters_count": len(clusters),
        "clusters": clusters,
    }, as_json=args.json, title="DUPLICATE INCIDENTS SCAN RESULTS")


# ---------------------------------------------------------------------------
# 4. Merge Command
# ---------------------------------------------------------------------------
def cmd_merge(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    canonical_id = args.canonical
    merge_ids = [m for m in args.merge_ids if m != canonical_id]
    if not merge_ids:
        output_result({"status": "error", "message": "At least one distinct merge_id is required"}, as_json=args.json)
        return

    # Check existence
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    all_ids = [canonical_id, *merge_ids]
    placeholders = ",".join("?" for _ in all_ids)
    rows = c.execute(f"SELECT incident_id, identity_json, current_facts_json FROM incidents WHERE incident_id IN ({placeholders})", all_ids).fetchall()
    found_map = {r[0]: (r[1], r[2]) for r in rows}
    conn.close()

    if canonical_id not in found_map:
        output_result({"status": "error", "message": f"Canonical incident {canonical_id} not found"}, as_json=args.json)
        return
    for mid in merge_ids:
        if mid not in found_map:
            output_result({"status": "error", "message": f"Merge incident {mid} not found"}, as_json=args.json)
            return

    # DRY RUN
    if not args.execute:
        preview = {
            "mode": "DRY_RUN (pass --execute to apply)",
            "status": "preview",
            "profile": args.profile,
            "canonical_id": canonical_id,
            "merge_ids": merge_ids,
            "canonical_identities": json.loads(found_map[canonical_id][0] or "[]"),
            "merge_identities": {mid: json.loads(found_map[mid][0] or "[]") for mid in merge_ids},
        }
        output_result(preview, as_json=args.json, title="MERGE DRY-RUN PREVIEW")
        return

    # EXECUTE MERGE
    backup_path = create_safety_backup(db_path, tag="merge")
    try:
        res = merge_incidents(db_path, canonical_id=canonical_id, merge_ids=merge_ids)

        # Refresh semantic vector
        _update_incident_semantic_vector(db_path, canonical_id)

        # Integrity verification
        conn = sqlite3.connect(db_path)
        c = conn.cursor()
        fk_check = c.execute("PRAGMA foreign_key_check").fetchall()
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        total_inc = c.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
        conn.close()

        summary = {
            "status": "success",
            "action": "merge_executed",
            "profile": args.profile,
            "canonical_id": canonical_id,
            "merged_ids": merge_ids,
            "backup_created": str(backup_path),
            "foreign_key_errors": len(fk_check),
            "integrity_check": integrity,
            "total_incidents_remaining": total_inc,
            "details": res,
        }
        output_result(summary, as_json=args.json, title="INCIDENT MERGE EXECUTED SUCCESSFULLY")
    except Exception as e:
        output_result({"status": "error", "action": "merge_failed", "error": str(e), "backup": str(backup_path)}, as_json=args.json)


# ---------------------------------------------------------------------------
# 5. Clean Roundup Command
# ---------------------------------------------------------------------------
def cmd_clean_roundup(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    inc_id = args.incident_id
    conn = sqlite3.connect(db_path)
    c = conn.cursor()

    row = c.execute("SELECT incident_id, identity_json, first_seen_at FROM incidents WHERE incident_id = ?", (inc_id,)).fetchone()
    if not row:
        conn.close()
        output_result({"status": "error", "message": f"Incident {inc_id} not found"}, as_json=args.json)
        return

    # Find associated messages
    obs_msgs = [r[0] for r in c.execute("SELECT message_id FROM observations WHERE incident_id = ?", (inc_id,)).fetchall()]
    src_msgs = [r[0] for r in c.execute("SELECT message_id FROM incident_sources WHERE incident_id = ?", (inc_id,)).fetchall()]
    all_msgs = sorted(set(obs_msgs + src_msgs))
    if args.message_id and args.message_id not in all_msgs:
        all_msgs.append(args.message_id)
    conn.close()

    # DRY RUN
    if not args.execute:
        preview = {
            "mode": "DRY_RUN (pass --execute to apply)",
            "status": "preview",
            "profile": args.profile,
            "incident_to_delete": inc_id,
            "identities": json.loads(row[1] or "[]"),
            "messages_to_exclude": all_msgs,
            "exclusion_reason": args.reason,
        }
        output_result(preview, as_json=args.json, title="CLEAN ROUNDUP DRY-RUN PREVIEW")
        return

    # EXECUTE CLEANUP
    backup_path = create_safety_backup(db_path, tag="clean_roundup")
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    try:
        c.execute("PRAGMA foreign_keys = ON")
        c.execute("BEGIN IMMEDIATE")

        # 1. Delete incident cascades
        c.execute("DELETE FROM incident_sources WHERE incident_id = ?", (inc_id,))
        c.execute("DELETE FROM incident_rule_state WHERE incident_id = ?", (inc_id,))
        c.execute("DELETE FROM incident_revisions WHERE incident_id = ?", (inc_id,))
        try:
            c.execute("DELETE FROM incident_identities WHERE incident_id = ?", (inc_id,))
        except sqlite3.OperationalError:
            pass
        try:
            c.execute("DELETE FROM incident_semantic_vectors WHERE incident_id = ?", (inc_id,))
        except sqlite3.OperationalError:
            pass
        c.execute("DELETE FROM incidents WHERE incident_id = ?", (inc_id,))

        # 2. Exclude observations
        for msg_id in all_msgs:
            c.execute(
                """
                UPDATE observations
                SET incident_id = NULL,
                    decision = 'excluded',
                    audit_json = json_set(audit_json, '$.decision_kind', 'excluded', '$.reason_codes', json(?))
                WHERE message_id = ?
                """,
                (json.dumps([args.reason]), msg_id),
            )
            c.execute(
                """
                UPDATE observation_rule_decisions
                SET incident_id = NULL,
                    decision_kind = 'excluded',
                    matched_rule_ids = '[]'
                WHERE message_id = ?
                """,
                (msg_id,),
            )

        conn.commit()
        conn.close()

        output_result({
            "status": "success",
            "action": "clean_roundup_executed",
            "profile": args.profile,
            "deleted_incident": inc_id,
            "excluded_messages": all_msgs,
            "reason": args.reason,
            "backup_created": str(backup_path),
        }, as_json=args.json, title="ROUNDUP INCIDENT PURGED SUCCESSFULLY")
    except Exception as e:
        conn.rollback()
        conn.close()
        output_result({"status": "error", "action": "clean_roundup_failed", "error": str(e), "backup": str(backup_path)}, as_json=args.json)


# ---------------------------------------------------------------------------
# 6. Reset Checkpoint Command
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 6. Promote Observation to Incident Command
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 6. Review Uncertain Observations Command (Radar for Missed Incidents)
# ---------------------------------------------------------------------------
def _build_incident_indexes(
    cur: sqlite3.Cursor,
) -> tuple[
    dict[str, set[str]],
    dict[str, set[str]],
    dict[str, set[str]],
    dict[str, set[str]],
    dict[str, dict[str, Any]],
]:
    ident_to_inc: dict[str, set[str]] = defaultdict(set)
    product_to_inc: dict[str, set[str]] = defaultdict(set)
    malware_to_inc: dict[str, set[str]] = defaultdict(set)
    actor_to_inc: dict[str, set[str]] = defaultdict(set)
    inc_info: dict[str, dict[str, Any]] = {}

    for row in cur.execute(
        "SELECT incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json FROM incidents"
    ).fetchall():
        inc_id = row["incident_id"]
        ident = json.loads(row["identity_json"]) if row["identity_json"] else []
        facts = json.loads(row["current_facts_json"]) if row["current_facts_json"] else []
        inc_info[inc_id] = {
            "first_seen_at": row["first_seen_at"],
            "last_seen_at": row["last_seen_at"],
            "ident": ident,
            "facts": facts,
        }
        for ik in ident:
            ik_str = str(ik).strip()
            if re.match(r"^(CVE-\d{4}-\d+|GHSA-[a-z0-9\-]+)", ik_str, re.IGNORECASE):
                ident_to_inc[ik_str.upper()].add(inc_id)
            elif ";" in ik_str:
                product_to_inc[ik_str.lower()].add(inc_id)
            else:
                actor_to_inc[ik_str.lower()].add(inc_id)

        for f in facts:
            ftype = str(f.get("type", "")).lower()
            val = str(f.get("value", "")).strip()
            for cve_match in re.findall(
                r"CVE-\d{4}-\d+|GHSA-[a-zA-Z0-9\-]+", val, re.IGNORECASE
            ):
                ident_to_inc[cve_match.upper()].add(inc_id)
            if "product" in ftype and ";" in val:
                product_to_inc[val.lower()].add(inc_id)
            elif "malware" in ftype and len(val) >= 3:
                malware_to_inc[val.lower()].add(inc_id)
            elif "actor" in ftype and len(val) >= 3:
                actor_to_inc[val.lower()].add(inc_id)

    return ident_to_inc, product_to_inc, malware_to_inc, actor_to_inc, inc_info


def _match_by_cve(
    msg_id: int,
    feat: dict[str, Any],
    audit: dict[str, Any],
    ident_to_inc: dict[str, set[str]],
) -> dict[str, Any] | None:
    identifiers = feat.get("identifiers", [])
    facts = feat.get("facts", [])
    event_time = feat.get("event_time") or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    canonical_url = audit.get("canonical_url") or f"https://t.me/c/1640733377/{msg_id}"

    found_cves = set()
    for id_val in identifiers:
        found_cves.add(str(id_val).strip().upper())
    for f in facts:
        for ev in f.get("evidence", []):
            for cve in re.findall(r"CVE-\d{4}-\d+|GHSA-[a-zA-Z0-9\-]+", str(ev), re.IGNORECASE):
                found_cves.add(cve.upper())

    cve_target_incs: dict[str, list[str]] = defaultdict(list)
    for cve in found_cves:
        if cve in ident_to_inc:
            for inc in ident_to_inc[cve]:
                cve_target_incs[inc].append(cve)

    if not cve_target_incs:
        return None

    sorted_incs = sorted(cve_target_incs.items(), key=lambda x: len(x[1]), reverse=True)
    best_inc, matched_ids = sorted_incs[0]
    return {
        "message_id": msg_id,
        "target_incident": best_inc,
        "reason": f"CVE: {', '.join(matched_ids)}",
        "facts": facts,
        "event_time": event_time,
        "canonical_url": canonical_url,
        "audit": audit,
    }


def _match_by_entities(
    msg_id: int,
    feat: dict[str, Any],
    audit: dict[str, Any],
    product_to_inc: dict[str, set[str]],
    malware_to_inc: dict[str, set[str]],
    actor_to_inc: dict[str, set[str]],
) -> dict[str, Any] | None:
    products = feat.get("vendors_products", [])
    actors = feat.get("actors", [])
    malware = feat.get("malware", [])
    facts = feat.get("facts", [])
    event_time = feat.get("event_time") or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    canonical_url = audit.get("canonical_url") or f"https://t.me/c/1640733377/{msg_id}"

    matched_other: dict[str, list[str]] = defaultdict(list)
    for mal in malware:
        m_low = mal.strip().lower()
        if m_low in malware_to_inc:
            for inc in malware_to_inc[m_low]:
                matched_other[inc].append(f"Malware:{mal}")
    for act in actors:
        a_low = act.strip().lower()
        if a_low in actor_to_inc and len(a_low) >= 4 and a_low not in ("unknown", "dprk", "china", "russia"):
            for inc in actor_to_inc[a_low]:
                matched_other[inc].append(f"Actor:{act}")
    for prod in products:
        p_low = prod.strip().lower()
        if p_low in product_to_inc and not any(gen in p_low for gen in ["linux;", "windows;", "cloud;", "wordpress;"]):
            for inc in product_to_inc[p_low]:
                matched_other[inc].append(f"Product:{prod}")

    for inc_id, reasons in matched_other.items():
        has_act = any("Actor" in r for r in reasons)
        has_mal = any("Malware" in r for r in reasons)
        has_prod = any("Product" in r for r in reasons)
        if (has_act and has_mal) or (has_act and has_prod) or (has_mal and has_prod):
            return {
                "message_id": msg_id,
                "target_incident": inc_id,
                "reason": f"Entity: {', '.join(reasons)}",
                "facts": facts,
                "event_time": event_time,
                "canonical_url": canonical_url,
                "audit": audit,
            }
    return None


def _match_single_observation(
    msg_id: int,
    feat: dict[str, Any],
    audit: dict[str, Any],
    ident_to_inc: dict[str, set[str]],
    product_to_inc: dict[str, set[str]],
    malware_to_inc: dict[str, set[str]],
    actor_to_inc: dict[str, set[str]],
) -> dict[str, Any] | None:
    cve_match = _match_by_cve(msg_id, feat, audit, ident_to_inc)
    if cve_match:
        return cve_match
    return _match_by_entities(
        msg_id, feat, audit, product_to_inc, malware_to_inc, actor_to_inc
    )


def _match_uncertain_observations(
    obs_rows: list[sqlite3.Row],
    ident_to_inc: dict[str, set[str]],
    product_to_inc: dict[str, set[str]],
    malware_to_inc: dict[str, set[str]],
    actor_to_inc: dict[str, set[str]],
) -> tuple[list[dict[str, Any]], int]:
    roundup_terms = (
        "tổng hợp", "điểm tin", "roundup", "recap", "weekly review", "daily review", "top vulnerabilities"
    )
    merges: list[dict[str, Any]] = []
    skipped_roundup = 0

    for row in obs_rows:
        msg_id = row["message_id"]
        feat = json.loads(row["features_json"]) if row["features_json"] else {}
        audit = json.loads(row["audit_json"]) if row["audit_json"] else {}
        identifiers = feat.get("identifiers", [])
        products = feat.get("vendors_products", [])
        facts = feat.get("facts", [])

        evidence_texts = [str(ev).lower() for f in facts for ev in f.get("evidence", [])]
        full_text = " ".join(evidence_texts)

        unique_vendors = {p.split(";")[0].strip().lower() for p in products if ";" in p}
        if len(unique_vendors) >= 4 or len(identifiers) >= 6 or any(rt in full_text for rt in roundup_terms):
            skipped_roundup += 1
            continue

        match = _match_single_observation(
            msg_id, feat, audit, ident_to_inc, product_to_inc, malware_to_inc, actor_to_inc
        )
        if match:
            merges.append(match)

    return merges, skipped_roundup


def _execute_uncertain_merges(
    db_path: Path,
    by_inc: dict[str, list[dict[str, Any]]],
    inc_info: dict[str, dict[str, Any]],
    merges: list[dict[str, Any]],
    profile: str,
) -> dict[str, Any]:
    backup_file = create_safety_backup(db_path, tag="uncertain_merge")
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys = ON")
        cur.execute("PRAGMA busy_timeout = 15000")
        cur.execute("BEGIN IMMEDIATE")

        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")

        for target_inc, items in by_inc.items():
            inc_data = inc_info[target_inc]
            curr_facts = list(inc_data["facts"])
            first_seen = inc_data["first_seen_at"]
            last_seen = inc_data["last_seen_at"]

            for item in items:
                mid = item["message_id"]
                ev_time = item["event_time"]
                c_url = item["canonical_url"]
                obs_facts = item["facts"]
                audit = item["audit"]

                if ev_time and ev_time < first_seen:
                    first_seen = ev_time
                if ev_time and ev_time > last_seen:
                    last_seen = ev_time

                for f in obs_facts:
                    f_val = f.get("value", "")
                    if f_val and not any(cf.get("value") == f_val for cf in curr_facts):
                        curr_facts.append(f)

                audit["decision_kind"] = "duplicate"
                audit["merged_into"] = target_inc
                audit["merge_reason"] = item["reason"]
                cur.execute(
                    "UPDATE observations SET incident_id = ?, decision = 'duplicate', audit_json = ? WHERE message_id = ?",
                    (target_inc, json.dumps(audit, ensure_ascii=False), mid),
                )
                cur.execute(
                    "INSERT OR IGNORE INTO incident_sources(incident_id, message_id, canonical_url, source_role) VALUES (?, ?, ?, 'update')",
                    (target_inc, mid, c_url),
                )
                rev_id = f"rev-merge-obs-{mid}"
                cur.execute(
                    "INSERT OR IGNORE INTO incident_revisions(revision_id, incident_id, observed_at, material_facts_json, source_message_id) VALUES (?, ?, ?, ?, ?)",
                    (rev_id, target_inc, ev_time or now_iso, json.dumps(obs_facts, ensure_ascii=False), mid),
                )
                cur.execute(
                    "INSERT INTO observation_reviews(message_id, action, reason, actor, created_at, version) VALUES (?, 'merge', ?, 'agent_ops', ?, 'v1')",
                    (mid, f"Merged into {target_inc} via {item['reason']}", now_iso),
                )

            cur.execute(
                "UPDATE incidents SET first_seen_at = ?, last_seen_at = ?, current_facts_json = ? WHERE incident_id = ?",
                (first_seen, last_seen, json.dumps(curr_facts, ensure_ascii=False), target_inc),
            )
            cur.execute(
                "INSERT INTO incident_changes(incident_id, kind, changed_at) VALUES (?, 'sources_merged', ?)",
                (target_inc, now_iso),
            )

        conn.commit()
        fk_errors = cur.execute("PRAGMA foreign_key_check").fetchall()
        integrity = cur.execute("PRAGMA integrity_check").fetchall()
    finally:
        conn.close()

    return {
        "status": "ok",
        "profile": profile,
        "backup_file": str(backup_file),
        "merged_observations_count": len(merges),
        "enriched_incidents_count": len(by_inc),
        "foreign_key_errors": len(fk_errors),
        "integrity_check": integrity[0][0] if integrity else "unknown",
    }


def cmd_review_uncertain(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    if getattr(args, "merge_eligible", False):
        execute = getattr(args, "execute", False)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            cur = conn.cursor()
            ident_to_inc, product_to_inc, malware_to_inc, actor_to_inc, inc_info = _build_incident_indexes(cur)
            obs_rows = cur.execute("""
                SELECT message_id, features_json, audit_json
                FROM observations
                WHERE decision = 'uncertain'
                ORDER BY message_id ASC
            """).fetchall()
            merges, skipped_roundup = _match_uncertain_observations(
                obs_rows, ident_to_inc, product_to_inc, malware_to_inc, actor_to_inc
            )
        finally:
            conn.close()

        by_inc: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for m in merges:
            by_inc[m["target_incident"]].append(m)

        if not execute:
            output_result({
                "status": "dry_run",
                "profile": args.profile,
                "total_uncertain_scanned": len(obs_rows),
                "skipped_roundup_count": skipped_roundup,
                "eligible_merges_count": len(merges),
                "target_incidents_count": len(by_inc),
                "planned_merges": [
                    {
                        "target_incident": inc_id,
                        "identities": inc_info[inc_id]["ident"],
                        "merged_messages_count": len(items),
                        "sample_messages": [f"#{item['message_id']} ({item['reason']})" for item in items[:5]],
                    }
                    for inc_id, items in sorted(by_inc.items(), key=lambda x: len(x[1]), reverse=True)
                ],
                "note": "Re-run with --execute to commit merges into state database.",
            }, as_json=args.json, title="UNCERTAIN OBSERVATIONS MERGE PREVIEW (DRY-RUN)")
            return

        summary = _execute_uncertain_merges(db_path, by_inc, inc_info, merges, args.profile)
        output_result(summary, as_json=args.json, title="UNCERTAIN OBSERVATIONS MERGE EXECUTION COMPLETED")
        return

    hours = getattr(args, "hours", 0) or (getattr(args, "days", 0) * 24)
    candidates = scan_uncertain_observations(db_path, hours=hours, limit=args.limit)

    output_result({
        "status": "ok",
        "profile": args.profile,
        "count": len(candidates),
        "candidates": candidates,
    }, as_json=args.json, title="UNCERTAIN OBSERVATIONS RADAR (POTENTIAL INCIDENTS)")


# ---------------------------------------------------------------------------
# 7. Promote Observation to Incident Command
# ---------------------------------------------------------------------------
def cmd_promote(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    obs_row = c.execute(
        "SELECT message_id, incident_id, features_json, decision, audit_json FROM observations WHERE message_id = ?",
        (args.message_id,),
    ).fetchone()
    if not obs_row:
        conn.close()
        output_result({"status": "error", "message": f"Observation with message_id {args.message_id} not found"}, as_json=args.json)
        return

    mid, existing_inc_id, feat_str, decision, audit_str = obs_row
    if existing_inc_id:
        conn.close()
        output_result({"status": "error", "message": f"Message {mid} already linked to incident {existing_inc_id}"}, as_json=args.json)
        return

    features = json.loads(feat_str) if feat_str else {}
    audit = json.loads(audit_str) if audit_str else {}
    
    # Target incident ID
    target_inc_id = args.incident_id or f"inc-{str(mid).zfill(6)}"
    if c.execute("SELECT 1 FROM incidents WHERE incident_id = ?", (target_inc_id,)).fetchone():
        target_inc_id = f"inc-{str(mid).zfill(6)}-promoted"

    # Extract timebounds
    event_time = (
        features.get("event_time")
        or audit.get("published_at")
        or audit.get("event_time")
        or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    )

    # Extract identities
    idents: list[str] = []
    seen_lower: set[str] = set()
    raw_candidates = (
        features.get("identifiers", [])
        + features.get("vendors_products", [])
        + [ti.get("value") for ti in audit.get("identity_shadow", {}).get("typed_identities", [])]
    )
    for raw in raw_candidates:
        if raw and str(raw).strip():
            norm = str(raw).strip()
            if norm.lower() not in seen_lower:
                seen_lower.add(norm.lower())
                idents.append(norm)
    if not idents:
        idents = [f"Observation-{mid}"]

    facts = features.get("facts") or []
    canonical_url = audit.get("canonical_url") or f"https://t.me/c/1640733377/{mid}"
    conn.close()

    if not args.execute:
        preview = {
            "mode": "DRY_RUN (pass --execute to apply)",
            "status": "preview",
            "profile": args.profile,
            "message_id": mid,
            "target_incident_id": target_inc_id,
            "first_seen_at": event_time,
            "last_seen_at": event_time,
            "identities": idents,
            "facts_count": len(facts),
            "canonical_url": canonical_url,
        }
        output_result(preview, as_json=args.json, title="PROMOTE OBSERVATION TO INCIDENT DRY-RUN")
        return

    backup_path = create_safety_backup(db_path, tag="promote")
    try:
        res = promote_observation(db_path, mid, target_inc_id)
        res["profile"] = args.profile
        res["backup_created"] = str(backup_path)
        output_result(res, as_json=args.json, title="OBSERVATION PROMOTED TO INCIDENT SUCCESSFULLY")
    except Exception as e:
        output_result({"status": "error", "action": "promote_failed", "error": str(e), "backup": str(backup_path)}, as_json=args.json)


# ---------------------------------------------------------------------------
# 7. Reset Checkpoint Command
# ---------------------------------------------------------------------------
def cmd_reset_checkpoint(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    curr_cp = c.execute("SELECT message_id FROM checkpoint LIMIT 1").fetchone()
    old_id = curr_cp[0] if curr_cp else 0
    max_msg = c.execute("SELECT MAX(message_id) FROM observations").fetchone()[0] or 0

    target_id = max_msg if args.to == "latest" else int(args.to)

    if not args.execute:
        conn.close()
        preview = {
            "mode": "DRY_RUN (pass --execute to apply)",
            "status": "preview",
            "profile": args.profile,
            "current_checkpoint": old_id,
            "target_checkpoint": target_id,
            "max_observed_message": max_msg,
        }
        output_result(preview, as_json=args.json, title="RESET CHECKPOINT DRY-RUN")
        return

    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    c.execute("UPDATE checkpoint SET message_id = ?, updated_at = ?", (target_id, now_iso))
    conn.commit()
    conn.close()

    output_result({
        "status": "success",
        "action": "checkpoint_reset",
        "profile": args.profile,
        "previous_checkpoint": old_id,
        "new_checkpoint": target_id,
        "updated_at": now_iso,
    }, as_json=args.json, title="CHECKPOINT RESET COMPLETED")


# ---------------------------------------------------------------------------
# 7. Vacuum Command
# ---------------------------------------------------------------------------
def cmd_vacuum(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    size_before = db_path.stat().st_size
    if not args.execute:
        output_result({
            "mode": "DRY_RUN (pass --execute to apply)",
            "status": "preview",
            "profile": args.profile,
            "db_path": str(db_path),
            "size_bytes": size_before,
            "size_mb": round(size_before / (1024 * 1024), 2),
        }, as_json=args.json, title="DATABASE VACUUM DRY-RUN")
        return

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA optimize")
    conn.execute("VACUUM")
    conn.close()

    size_after = db_path.stat().st_size
    output_result({
        "status": "success",
        "action": "vacuum_executed",
        "profile": args.profile,
        "size_before_mb": round(size_before / (1024 * 1024), 2),
        "size_after_mb": round(size_after / (1024 * 1024), 2),
        "saved_bytes": max(0, size_before - size_after),
    }, as_json=args.json, title="DATABASE VACUUM COMPLETED")


# ---------------------------------------------------------------------------
# CLI Argument Parsing
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 9. Morning Digest & Alert Publishing Commands
# ---------------------------------------------------------------------------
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

    bot_token = env_vars.get(f"{profile.upper()}_BOT_TOKEN") or env_vars.get("MTI_BOT_TOKEN")
    chat_id = env_vars.get(f"{profile.upper()}_DESTINATION_CHAT") or env_vars.get("MTI_DESTINATION_CHAT")
    if not (bot_token and chat_id):
        raise ValueError(f"Missing {profile.upper()}_BOT_TOKEN or {profile.upper()}_DESTINATION_CHAT in environment")

    return TelegramNotifierConfig(bot_token=bot_token, destination_chat=chat_id)


def cmd_publish_morning_digest(args: argparse.Namespace) -> None:
    import asyncio

    import aiohttp

    from mbi.adapters.publishing.telegram import create_telegram_notifier
    from mbi.adapters.state.morning_digest import PublishMorningDigestUseCase

    db_path = get_profile_db_path(args.profile)
    if not db_path.is_file():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    use_case = PublishMorningDigestUseCase(db_path)
    start_time = None
    end_time = None
    if getattr(args, "hours", 0) > 0:
        end_time = datetime.now()
        start_time = end_time - timedelta(hours=args.hours)
    elif getattr(args, "days", 0) > 0:
        end_time = datetime.now()
        start_time = end_time - timedelta(days=args.days)

    report = use_case.compile_digest(start_time=start_time, end_time=end_time)

    if not args.execute:
        html_chunks = use_case.render_telegram_html(report)
        preview = {
            "mode": "DRY_RUN (pass --execute to send via Telegram)",
            "profile": args.profile,
            "window": f"{report.start_time} -> {report.end_time}",
            "total_incidents": report.total_incidents,
            "total_sources": report.total_sources,
            "vulnerabilities_count": len(report.vulnerabilities),
            "campaigns_count": len(report.campaigns),
            "vulnerabilities": [
                {
                    "id": v.incident_id,
                    "title": v.title,
                    "priority": v.priority,
                    "source_count": v.source_count,
                    "cves": list(v.cves),
                    "summary": v.summary[:100],
                }
                for v in report.vulnerabilities
            ],
            "campaigns": [
                {
                    "id": c.incident_id,
                    "title": c.title,
                    "priority": c.priority,
                    "source_count": c.source_count,
                    "malware": list(c.malware),
                    "summary": c.summary[:100],
                }
                for c in report.campaigns
            ],
            "telegram_html_chunks_count": len(html_chunks),
            "sample_chunk": html_chunks[0] if html_chunks else "",
        }
        output_result(preview, as_json=args.json, title="MORNING DIGEST PREVIEW (DRY-RUN)")
        return

    async def _send() -> None:
        cfg = _get_telegram_notifier(args.profile)
        timeout = aiohttp.ClientTimeout(total=60.0)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            notifier = create_telegram_notifier(cfg, http=http)
            await use_case.execute(notifier, start_time=start_time, end_time=end_time)

    asyncio.run(_send())
    output_result({
        "status": "success",
        "action": "morning_digest_published",
        "profile": args.profile,
        "window": f"{report.start_time} -> {report.end_time}",
        "total_incidents": report.total_incidents,
        "total_sources": report.total_sources,
        "vulnerabilities_count": len(report.vulnerabilities),
        "campaigns_count": len(report.campaigns),
    }, as_json=args.json, title="MORNING DIGEST PUBLISHED TO TELEGRAM")


def cmd_publish_evening_digest(args: argparse.Namespace) -> None:
    import asyncio

    import aiohttp

    from mbi.adapters.publishing.telegram import create_telegram_notifier
    from mbi.adapters.state.evening_digest import PublishEveningDigestUseCase

    db_path = get_profile_db_path(args.profile)
    if not db_path.is_file():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    use_case = PublishEveningDigestUseCase(db_path)
    start_time = None
    end_time = None
    if getattr(args, "hours", 0) > 0:
        end_time = datetime.now()
        start_time = end_time - timedelta(hours=args.hours)
    elif getattr(args, "days", 0) > 0:
        end_time = datetime.now()
        start_time = end_time - timedelta(days=args.days)

    report = use_case.compile_digest(start_time=start_time, end_time=end_time)

    if not args.execute:
        html_chunks = use_case.render_telegram_html(report)
        preview = {
            "mode": "DRY_RUN (pass --execute to send via Telegram)",
            "profile": args.profile,
            "window": f"{report.start_time} -> {report.end_time}",
            "total_incidents": report.total_incidents,
            "total_sources": report.total_sources,
            "vulnerabilities_count": len(report.vulnerabilities),
            "campaigns_count": len(report.campaigns),
            "vulnerabilities": [
                {
                    "id": v.incident_id,
                    "title": v.title,
                    "priority": v.priority,
                    "source_count": v.source_count,
                    "cves": list(v.cves),
                    "summary": v.summary,
                }
                for v in report.vulnerabilities
            ],
            "campaigns": [
                {
                    "id": c.incident_id,
                    "title": c.title,
                    "priority": c.priority,
                    "source_count": c.source_count,
                    "malware": list(c.malware),
                    "summary": c.summary,
                }
                for c in report.campaigns
            ],
            "telegram_html_chunks_count": len(html_chunks),
            "sample_chunk": html_chunks[0] if html_chunks else "",
        }
        output_result(preview, as_json=args.json, title="EVENING DIGEST PREVIEW (DRY-RUN)")
        return

    async def _send() -> None:
        cfg = _get_telegram_notifier(args.profile)
        timeout = aiohttp.ClientTimeout(total=60.0)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            notifier = create_telegram_notifier(cfg, http=http)
            await use_case.execute(notifier, start_time=start_time, end_time=end_time)

    asyncio.run(_send())
    output_result({
        "status": "success",
        "action": "evening_digest_published",
        "profile": args.profile,
        "window": f"{report.start_time} -> {report.end_time}",
        "total_incidents": report.total_incidents,
        "total_sources": report.total_sources,
        "vulnerabilities_count": len(report.vulnerabilities),
        "campaigns_count": len(report.campaigns),
    }, as_json=args.json, title="EVENING DIGEST PUBLISHED TO TELEGRAM")


def cmd_test_alert(args: argparse.Namespace) -> None:
    import asyncio

    import aiohttp

    from mbi.adapters.publishing.telegram import create_telegram_notifier
    from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

    db_path = get_profile_db_path(args.profile)
    detail = get_incident_detail(db_path, args.incident_id)
    if not detail:
        output_result({"status": "error", "message": f"Incident {args.incident_id} not found"}, as_json=args.json)
        return

    inc = detail
    facts = inc.get("current_facts", [])
    identities = inc.get("identity_keys", [])
    sources = inc.get("sources", [])
    source_url = sources[0].get("canonical_url") if sources else None
    title = identities[0] if identities else f"Sự cố {args.incident_id}"

    use_case = PublishRealtimeIncidentAlertUseCase()
    matched_rules = list(dict.fromkeys(
        r for o in detail.get("observations", []) for r in o.get("matched_rule_ids", []) if r
    ))

    if args.type in ("new", "emergency"):
        alert = use_case.evaluate_new_incident(
            incident_id=args.incident_id,
            facts=facts,
            identities=identities,
            source_link=source_url,
            title=title,
            rules_matched=matched_rules,
        )
        html_text = use_case.render_html(alert)
        if not args.execute:
            output_result({
                "mode": "DRY_RUN (pass --execute to send via Telegram)",
                "alert_type": "new_incident_alert",
                "incident_id": args.incident_id,
                "category": alert.category,
                "summary": alert.summary,
                "html_preview": html_text,
            }, as_json=args.json, title="NEW INCIDENT ALERT PREVIEW (DRY-RUN)")
            return

        async def _send() -> None:
            from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
            tracker = SQLiteAlertTracker(db_path) if db_path else None
            cfg = _get_telegram_notifier(args.profile)
            timeout = aiohttp.ClientTimeout(total=30.0)
            async with aiohttp.ClientSession(timeout=timeout) as http:
                notifier = create_telegram_notifier(cfg, http=http)
                await use_case.execute(alert, notifier, tracker=tracker)

        asyncio.run(_send())
        output_result({
            "status": "success",
            "action": "new_incident_alert_published",
            "incident_id": args.incident_id,
            "category": alert.category,
        }, as_json=args.json, title="NEW INCIDENT ALERT PUBLISHED")

    elif args.type in ("update", "delta"):
        substantive_facts = [
            f for f in facts
            if str(f.get("type", "")).lower() not in ("affected_product", "affected_products", "vendor")
        ]
        new_facts = substantive_facts if substantive_facts else facts
        prev_facts = [f for f in facts if f not in new_facts]
        alert_candidate = use_case.evaluate_update(
            incident_id=args.incident_id,
            previous_facts=prev_facts,
            new_facts=new_facts,
            identities=identities,
            source_link=source_url,
            title=title,
        )
        if not alert_candidate:
            from mbi.application.publishing.realtime_alert import RealtimeIncidentAlert
            alert = RealtimeIncidentAlert(
                incident_id=args.incident_id,
                is_new=False,
                category="update",
                summary="Cập nhật bản vá chính thức và các biện pháp giảm thiểu từ nhà cung cấp.",
                source_link=source_url,
            )
        else:
            alert = alert_candidate

        from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
        tracker = SQLiteAlertTracker(db_path) if db_path else None
        reply_id = args.reply_to or (tracker.get_initial_alert_message_id(args.incident_id) if tracker else None)

        html_text = use_case.render_html(alert)
        if not args.execute:
            output_result({
                "mode": "DRY_RUN (pass --execute to send via Telegram)",
                "alert_type": "incident_update_alert",
                "incident_id": args.incident_id,
                "reply_to_message_id": reply_id,
                "summary": alert.summary,
                "html_preview": html_text,
            }, as_json=args.json, title="INCIDENT UPDATE ALERT PREVIEW (DRY-RUN)")
            return

        async def _send() -> None:
            cfg = _get_telegram_notifier(args.profile)
            timeout = aiohttp.ClientTimeout(total=30.0)
            async with aiohttp.ClientSession(timeout=timeout) as http:
                notifier = create_telegram_notifier(cfg, http=http)
                await use_case.execute(alert, notifier, reply_to_message_id=reply_id, tracker=tracker)

        asyncio.run(_send())
        output_result({
            "status": "success",
            "action": "incident_update_published",
            "incident_id": args.incident_id,
            "reply_to_message_id": reply_id,
            "summary": alert.summary,
        }, as_json=args.json, title="INCIDENT UPDATE PUBLISHED")

def main(argv: list[str] | None = None) -> int:
    base_parser = argparse.ArgumentParser(add_help=False)
    base_parser.add_argument("--profile", "-p", default="mti", help="Profile ID (default: mti)")
    base_parser.add_argument("--json", action="store_true", help="Output results as machine-readable JSON")

    parser = argparse.ArgumentParser(
        prog="agent_ops",
        parents=[base_parser],
        description="MBI Agent Operations & Intelligent Database Management CLI Tool",
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    # 1. Health
    subparsers.add_parser("health", parents=[base_parser], help="Check system, database, checkpoint lag and API health")

    # 2. Inspect
    inspect_p = subparsers.add_parser("inspect", parents=[base_parser], help="Inspect incidents, observations, or single incident details")
    inspect_p.add_argument("--incident-id", "-i", help="Inspect single incident detail in depth")
    inspect_p.add_argument("--hours", type=int, default=0, help="Filter incidents within last N hours")
    inspect_p.add_argument("--days", type=int, default=0, help="Filter incidents within last N days")
    inspect_p.add_argument("--cve", help="Filter incidents by CVE (e.g. CVE-2026-35273)")
    inspect_p.add_argument("--search", "-s", help="Search incidents by keyword in identities or facts")
    inspect_p.add_argument("--observations", "-o", action="store_true", help="Inspect observations instead of incidents")
    inspect_p.add_argument("--decision", choices=["matched", "excluded", "duplicate", "uncertain", "new_incident"], help="Filter observations by decision")
    inspect_p.add_argument("--message-id", "-m", type=int, help="Filter observation by specific message ID")
    inspect_p.add_argument("--limit", "-l", type=int, default=10, help="Max results to return (default: 10)")

    # 3. Scan Duplicates
    scan_p = subparsers.add_parser("scan-duplicates", parents=[base_parser], help="Scan for duplicate / fragmented incidents by CVE and semantic similarity")
    scan_p.add_argument("--hours", type=int, default=0, help="Time window in hours to scan (default: 0 for all/infinite, or specify N hours)")
    scan_p.add_argument("--threshold", type=float, default=0.72, help="Cosine similarity threshold for TF-IDF (default: 0.72)")
    scan_p.add_argument("--merge-eligible", action="store_true", help="Group and merge all eligible fragmented incidents across the database")
    scan_p.add_argument("--execute", action="store_true", help="Execute merge (omitting runs in dry-run mode)")

    # 4. Merge
    merge_p = subparsers.add_parser("merge", parents=[base_parser], help="Merge one or more duplicate incidents into a canonical incident")
    merge_p.add_argument("--canonical", "-c", required=True, help="Canonical incident ID to retain")
    merge_p.add_argument("--merge-ids", "-m", nargs="+", required=True, help="Incident IDs to merge into canonical")
    merge_p.add_argument("--reason", default="agent_curated_merge", help="Audit reason for merge")
    merge_p.add_argument("--execute", action="store_true", help="Execute merge (omitting runs in dry-run mode)")

    # 5. Clean Roundup
    clean_p = subparsers.add_parser("clean-roundup", parents=[base_parser], help="Purge false-positive roundup digest incident and mark message excluded")
    clean_p.add_argument("--incident-id", "-i", required=True, help="False positive incident ID to delete")
    clean_p.add_argument("--message-id", "-m", type=int, help="Specific message ID to mark as excluded")
    clean_p.add_argument("--reason", default="aggregate_roundup_report", help="Exclusion reason code")
    clean_p.add_argument("--execute", action="store_true", help="Execute deletion (omitting runs in dry-run mode)")

    # 6. Review Uncertain Observations
    review_p = subparsers.add_parser("review-uncertain", parents=[base_parser], help="Scan and review high-potential uncertain observations for promotion")
    review_p.add_argument("--hours", type=int, default=0, help="Time window in hours to scan (default: 0 for all/infinite, or specify N hours)")
    review_p.add_argument("--days", type=int, default=0, help="Time window in days to scan")
    review_p.add_argument("--limit", "-l", type=int, default=15, help="Max candidates to return (default: 15)")
    review_p.add_argument("--merge-eligible", action="store_true", help="Scan and merge uncertain observations matching existing confirmed incidents")
    review_p.add_argument("--execute", action="store_true", help="Execute merge (omitting runs in dry-run mode)")

    # 7. Promote Observation to Incident
    promote_p = subparsers.add_parser("promote", parents=[base_parser], help="Promote an uncertain / unassigned observation to a verified incident")
    promote_p.add_argument("--message-id", "-m", type=int, required=True, help="Observation message ID to promote")
    promote_p.add_argument("--incident-id", "-i", help="Custom incident ID (default: inc-<message_id>)")
    promote_p.add_argument("--execute", action="store_true", help="Execute promotion (omitting runs in dry-run mode)")

    # 7. Reset Checkpoint
    cp_p = subparsers.add_parser("reset-checkpoint", parents=[base_parser], help="Reset checkpoint to latest or specified message ID")
    cp_p.add_argument("--to", default="latest", help="'latest' or integer message ID")
    cp_p.add_argument("--execute", action="store_true", help="Execute reset (omitting runs in dry-run mode)")

    # 9. Publish Morning Digest
    digest_p = subparsers.add_parser("publish-morning-digest", parents=[base_parser], help="Compile and publish 08:00 AM threat intelligence digest (2 tables sorted by severity & sources)")
    digest_p.add_argument("--hours", type=int, default=0, help="Time window in hours (default: 18h yesterday -> 8h today)")
    digest_p.add_argument("--days", type=int, default=0, help="Time window in days")
    digest_p.add_argument("--execute", action="store_true", help="Send to Telegram (omitting runs in dry-run preview mode)")

    # Publish Evening Digest
    evening_p = subparsers.add_parser("publish-evening-digest", parents=[base_parser], help="Compile and publish 18:00 PM threat intelligence digest (2 tables sorted by severity & sources)")
    evening_p.add_argument("--hours", type=int, default=0, help="Time window in hours")
    evening_p.add_argument("--days", type=int, default=0, help="Time window in days")
    evening_p.add_argument("--execute", action="store_true", help="Send to Telegram (omitting runs in dry-run preview mode)")

    # 10. Test Alert
    alert_p = subparsers.add_parser("test-alert", parents=[base_parser], help="Test Emergency Flash Alert or Event Delta Update for an incident")
    alert_p.add_argument("--type", choices=["new", "update", "emergency", "delta"], default="new", help="Alert type (new incident alert or update)")
    alert_p.add_argument("--incident-id", "-i", required=True, help="Incident ID to test")
    alert_p.add_argument("--reply-to", type=int, default=None, help="Explicit Telegram message ID to reply to")
    alert_p.add_argument("--execute", action="store_true", help="Send to Telegram (omitting runs in dry-run preview mode)")

    # 8. Vacuum
    vac_p = subparsers.add_parser("vacuum", parents=[base_parser], help="Run database vacuum and query optimization")
    vac_p.add_argument("--execute", action="store_true", help="Execute vacuum (omitting runs in dry-run mode)")

    args = parser.parse_args(argv)

    handlers = {
        "health": cmd_health,
        "inspect": cmd_inspect,
        "scan-duplicates": cmd_scan_duplicates,
        "merge": cmd_merge,
        "clean-roundup": cmd_clean_roundup,
        "review-uncertain": cmd_review_uncertain,
        "promote": cmd_promote,
        "reset-checkpoint": cmd_reset_checkpoint,
        "vacuum": cmd_vacuum,
        "publish-morning-digest": cmd_publish_morning_digest,
        "publish-evening-digest": cmd_publish_evening_digest,
        "test-alert": cmd_test_alert,
    }

    try:
        handlers[args.subcommand](args)
        return 0
    except Exception as error:
        if args.json:
            print(json.dumps({"status": "error", "error": str(error)}, ensure_ascii=False))
        else:
            print(f"Error executing agent_ops {args.subcommand}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
