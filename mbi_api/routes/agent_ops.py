"""Administrative Agent Operations routes for MBI API.

Exposes endpoints for system health, checkpoint lag, duplicate incident scanning,
domain-safe merging, false-positive cleanup, unassigned observation promotion,
checkpoint reset, and database maintenance.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tomllib
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi.adapters.analysis.semantic_matcher import TFIDFVectorEncoder, cosine_similarity
from mbi.adapters.state.incident_management import (
    get_incident_detail,
    merge_incidents,
    promote_observation,
    scan_uncertain_observations,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CVE_PATTERN = re.compile(r"CVE-\d{4}-\d+", re.IGNORECASE)


def get_profile_db_path(profile: str = "mti") -> Path:
    """Resolve database path from profile runtime.toml or fallback default."""
    rt_file = _PROJECT_ROOT / f"config/profiles/{profile}/runtime.toml"
    if rt_file.is_file():
        try:
            data = tomllib.loads(rt_file.read_text(encoding="utf-8"))
            db_val = data.get("runtime", {}).get("database")
            if db_val:
                candidate = Path(db_val)
                if candidate.is_absolute():
                    return candidate
                return _PROJECT_ROOT / candidate
        except Exception:
            pass
    std = _PROJECT_ROOT / f"data/{profile}/state.sqlite"
    if std.is_file():
        return std
    legacy = _PROJECT_ROOT / f"data/{profile}/{profile}-state.sqlite"
    if legacy.is_file():
        return legacy
    return std


def create_safety_backup(db_path: Path, tag: str = "ops") -> Path:
    """Create a timestamped safety backup using SQLite online backup API."""
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"{db_path.name}.bak_{tag}_{timestamp}"

    src_conn = sqlite3.connect(db_path)
    dst_conn = sqlite3.connect(backup_path)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return backup_path


def compute_eligible_merge_plans(  # noqa: C901
    db_path: Path,
    hours: int = 0,
    threshold: float = 0.72,
) -> list[dict[str, Any]]:
    """Compute eligible merge clusters using CVE overlap and graph union-find."""
    conn = sqlite3.connect(db_path)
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
        full_text = " ".join([str(x) for x in idents] + [str(f.get("value", "")) for f in facts if isinstance(f, dict)])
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

    # 1. Cluster by exact CVE overlap (Anti-Roundup Guard: max 4 CVEs)
    cve_to_ids: dict[str, set[str]] = defaultdict(set)
    for inc_id, meta in incidents_meta.items():
        if 0 < len(meta["cves"]) <= 4:
            for cve in meta["cves"]:
                cve_to_ids[cve].add(inc_id)

    for cve, ids in cve_to_ids.items():
        if len(ids) > 1:
            id_list = sorted(ids)
            for idx in range(1, len(id_list)):
                union(id_list[0], id_list[idx])

    # 2. Cluster by ttl_expired observations
    try:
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
                    union(inc_id, cand_id)
    except sqlite3.OperationalError:
        pass

    # 3. Cluster specific campaign overlaps (e.g. Teams & AD CS)
    teams_adcs = [
        inc_id for inc_id, meta in incidents_meta.items()
        if any("teams" in str(x).lower() for x in meta["identities"])
        and any("ad cs" in str(x).lower() or "certificate services" in str(x).lower() for x in meta["identities"])
    ]
    if len(teams_adcs) > 1:
        for idx in range(1, len(teams_adcs)):
            union(teams_adcs[0], teams_adcs[idx])

    conn.close()

    # Group all connected components
    groups: dict[str, list[str]] = defaultdict(list)
    for inc_id in incidents_meta:
        root = find(inc_id)
        groups[root].append(inc_id)

    merge_plans: list[dict[str, Any]] = []
    for root, members in groups.items():
        if len(members) > 1:
            canonical = max(members, key=lambda m: (incidents_meta[m]["obs_count"], -len(incidents_meta[m]["first_seen"])))
            merges = [m for m in members if m != canonical]
            merge_plans.append({
                "canonical": canonical,
                "merges": merges,
                "cves": sorted(set(cve for m in members for cve in incidents_meta[m]["cves"])),
                "identities": list(dict.fromkeys(ident for m in members for ident in incidents_meta[m]["identities"])),
                "member_count": len(members),
            })

    return merge_plans


def _refresh_semantic_vector(db_path: Path, canonical_id: str) -> None:
    """Update incident_semantic_vectors for a canonical incident."""
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    row = c.execute(
        "SELECT identity_json, current_facts_json FROM incidents WHERE incident_id = ?",
        (canonical_id,),
    ).fetchone()
    if row:
        idents = json.loads(row[0]) if row[0] else []
        facts = json.loads(row[1]) if row[1] else []
        full_text = " ".join([str(x) for x in idents] + [str(f.get("value", "")) for f in facts if isinstance(f, dict)])
        encoder = TFIDFVectorEncoder()
        vec = encoder.encode(full_text)
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        try:
            c.execute(
                """
                INSERT INTO incident_semantic_vectors(incident_id, text_content, vector_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(incident_id) DO UPDATE SET
                    text_content = excluded.text_content,
                    vector_json = excluded.vector_json,
                    updated_at = excluded.updated_at
                """,
                (canonical_id, full_text[:1000], json.dumps(vec), now_iso),
            )
            conn.commit()
        except sqlite3.OperationalError:
            pass
    conn.close()


def _get_telegram_notifier(profile: str = "mti"):
    from mbi.adapters.publishing.telegram import TelegramNotifierConfig

    env_file = _PROJECT_ROOT / ".env"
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


# ---------------------------------------------------------------------------
# API Handlers
# ---------------------------------------------------------------------------

async def get_ops_health(request: Request) -> JSONResponse:
    """Return comprehensive database health, checkpoint lag, and AI tool availability."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)

    health_data: dict[str, Any] = {
        "status": "ok",
        "profile": profile_id,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "database": {
            "path": str(db_path),
            "exists": db_path.exists(),
        },
        "pipeline": {},
        "tools": {
            "agy": bool(shutil.which("agy")),
            "codex": bool(shutil.which("codex")),
            "opencode": bool(shutil.which("opencode")),
        },
    }

    if db_path.exists():
        size_bytes = db_path.stat().st_size
        health_data["database"]["size_bytes"] = size_bytes
        health_data["database"]["size_mb"] = round(size_bytes / (1024 * 1024), 2)
        try:
            conn = sqlite3.connect(db_path)
            c = conn.cursor()
            jm = c.execute("PRAGMA journal_mode").fetchone()[0]
            health_data["database"]["journal_mode"] = jm

            tables = set(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())
            counts: dict[str, int] = {}
            safe_table_queries = {
                "incidents": "SELECT COUNT(*) FROM incidents",
                "observations": "SELECT COUNT(*) FROM observations",
                "delivery_outbox": "SELECT COUNT(*) FROM delivery_outbox",
                "runs": "SELECT COUNT(*) FROM runs",
                "checkpoint": "SELECT COUNT(*) FROM checkpoint",
            }
            for tbl, query in safe_table_queries.items():
                if tbl in tables:
                    counts[tbl] = c.execute(query).fetchone()[0]
            health_data["database"]["table_counts"] = counts

            max_msg = 0
            if "observations" in tables:
                max_msg = c.execute("SELECT MAX(message_id) FROM observations").fetchone()[0] or 0
            last_cp = 0
            cp_time = None
            if "checkpoint" in tables:
                cp_row = c.execute("SELECT message_id, updated_at FROM checkpoint LIMIT 1").fetchone()
                if cp_row:
                    last_cp = cp_row[0] or 0
                    cp_time = cp_row[1]

            lag = max(0, max_msg - last_cp)
            health_data["pipeline"] = {
                "max_observed_message_id": max_msg,
                "last_processed_message_id": last_cp,
                "checkpoint_updated_at": cp_time,
                "lag_messages": lag,
                "is_up_to_date": lag == 0,
            }
            conn.close()
        except Exception as err:
            health_data["database"]["error"] = str(err)
            health_data["status"] = "degraded"

    return JSONResponse(health_data)


async def list_ops_observations(request: Request) -> JSONResponse:
    """List observations filtered by decision or message ID for operational inspection."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.exists():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    decision = request.query_params.get("decision")
    msg_id = request.query_params.get("message_id")
    limit_str = request.query_params.get("limit", "20")
    try:
        limit = max(1, min(int(limit_str), 200))
    except ValueError:
        limit = 20

    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    query = "SELECT message_id, incident_id, decision, audit_json FROM observations"
    params: list[Any] = []
    conds = []
    if decision:
        conds.append("decision = ?")
        params.append(decision)
    if msg_id:
        try:
            conds.append("message_id = ?")
            params.append(int(msg_id))
        except ValueError:
            pass
    if conds:
        query += " WHERE " + " AND ".join(conds)
    query += " ORDER BY message_id DESC LIMIT ?"
    params.append(limit)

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

    return JSONResponse({
        "status": "ok",
        "profile": profile_id,
        "count": len(obs_list),
        "observations": obs_list,
    })


async def scan_ops_duplicates(request: Request) -> JSONResponse:
    """Scan for duplicate/fragmented incidents by CVE match and semantic TF-IDF similarity."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.exists():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    hours_str = request.query_params.get("hours", "0")
    threshold_str = request.query_params.get("threshold", "0.72")
    try:
        hours = max(0, int(hours_str))
    except ValueError:
        hours = 0
    try:
        threshold = max(0.1, min(1.0, float(threshold_str)))
    except ValueError:
        threshold = 0.72

    conn = sqlite3.connect(db_path)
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
    conn.close()

    encoder = TFIDFVectorEncoder()
    incidents_meta: dict[str, dict[str, Any]] = {}
    cve_to_ids: dict[str, list[str]] = {}
    vectors: dict[str, list[float]] = {}

    for inc_id, first_seen, last_seen, id_json, facts_json, obs_count in rows:
        idents = json.loads(id_json) if id_json else []
        facts = json.loads(facts_json) if facts_json else []
        full_text = " ".join([str(x) for x in idents] + [str(f.get("value", "")) for f in facts if isinstance(f, dict)])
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
        vectors[inc_id] = encoder.encode(full_text)
        for cve in cves:
            cve_to_ids.setdefault(cve, []).append(inc_id)

    # 1. Cluster by exact CVE overlap
    clusters: list[dict[str, Any]] = []
    clustered_ids: set[str] = set()

    for cve, ids in sorted(cve_to_ids.items()):
        unique_ids = [i for i in ids if i in incidents_meta]
        if len(unique_ids) > 1:
            canonical = max(unique_ids, key=lambda i: (incidents_meta[i]["obs_count"], -len(incidents_meta[i]["first_seen"])))
            merge_ids = [i for i in unique_ids if i != canonical]
            clusters.append({
                "type": "cve_overlap",
                "cve": cve,
                "canonical_id": canonical,
                "merge_ids": merge_ids,
                "canonical_identities": incidents_meta[canonical]["identities"],
                "merge_identities": [incidents_meta[m]["identities"] for m in merge_ids],
                "score": 1.0,
                "reason": f"Trùng khớp mã {cve}",
            })
            clustered_ids.update(unique_ids)

    # 2. Cluster by high semantic similarity (TF-IDF >= threshold)
    inc_ids_list = list(incidents_meta.keys())
    for i in range(len(inc_ids_list)):
        id_a = inc_ids_list[i]
        for j in range(i + 1, len(inc_ids_list)):
            id_b = inc_ids_list[j]
            if id_a in clustered_ids and id_b in clustered_ids:
                continue
            sim = cosine_similarity(vectors[id_a], vectors[id_b])
            if sim >= threshold:
                canonical = id_a if incidents_meta[id_a]["obs_count"] >= incidents_meta[id_b]["obs_count"] else id_b
                merge_id = id_b if canonical == id_a else id_a
                clusters.append({
                    "type": "semantic_similarity",
                    "cve": None,
                    "canonical_id": canonical,
                    "merge_ids": [merge_id],
                    "canonical_identities": incidents_meta[canonical]["identities"],
                    "merge_identities": [incidents_meta[merge_id]["identities"]],
                    "score": round(sim, 3),
                    "reason": f"Độ tương đồng ngữ nghĩa cao ({sim:.2f})",
                })

    eligible_plans = compute_eligible_merge_plans(db_path, hours=hours, threshold=threshold)

    return JSONResponse({
        "status": "ok",
        "profile": profile_id,
        "scanned_incidents": len(rows),
        "duplicate_clusters_count": len(clusters),
        "clusters": clusters,
        "eligible_merge_plans": eligible_plans,
    })


async def merge_ops_incidents(request: Request) -> JSONResponse:
    """Merge duplicate incidents into canonical incident with dry-run preview and safety backup."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.exists():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)

    canonical_id = body.get("canonical_id")
    raw_merge_ids = body.get("merge_ids") or []
    if not canonical_id or not isinstance(raw_merge_ids, list):
        return JSONResponse({"error": "canonical_id (str) and merge_ids (list) are required"}, status_code=400)

    merge_ids = [m for m in raw_merge_ids if m != canonical_id]
    if not merge_ids:
        return JSONResponse({"error": "At least one distinct merge_id is required"}, status_code=400)

    execute = bool(body.get("execute", False))
    reason = str(body.get("reason", "agent_curated_merge"))

    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    all_ids = [canonical_id, *merge_ids]
    placeholders = ",".join("?" for _ in all_ids)
    query = f"SELECT incident_id, identity_json, current_facts_json FROM incidents WHERE incident_id IN ({placeholders})"  # nosec B608
    rows = c.execute(query, all_ids).fetchall()
    found_map = {r[0]: (r[1], r[2]) for r in rows}
    conn.close()

    if canonical_id not in found_map:
        return JSONResponse({"error": f"Canonical incident '{canonical_id}' not found"}, status_code=404)
    for mid in merge_ids:
        if mid not in found_map:
            return JSONResponse({"error": f"Merge incident '{mid}' not found"}, status_code=404)

    # DRY RUN
    if not execute:
        return JSONResponse({
            "mode": "dry_run",
            "status": "preview",
            "profile": profile_id,
            "canonical_id": canonical_id,
            "merge_ids": merge_ids,
            "canonical_identities": json.loads(found_map[canonical_id][0] or "[]"),
            "merge_identities": {mid: json.loads(found_map[mid][0] or "[]") for mid in merge_ids},
            "reason": reason,
        })

    # EXECUTE MERGE
    backup_path = create_safety_backup(db_path, tag="merge")
    try:
        res = merge_incidents(db_path, canonical_id=canonical_id, merge_ids=merge_ids)
        _refresh_semantic_vector(db_path, canonical_id)

        conn = sqlite3.connect(db_path)
        c = conn.cursor()
        fk_check = c.execute("PRAGMA foreign_key_check").fetchall()
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        total_inc = c.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
        conn.close()

        return JSONResponse({
            "status": "success",
            "action": "merge_executed",
            "profile": profile_id,
            "canonical_id": canonical_id,
            "merged_ids": merge_ids,
            "backup_created": str(backup_path),
            "foreign_key_errors": len(fk_check),
            "integrity_check": integrity,
            "total_incidents_remaining": total_inc,
            "details": res,
        })
    except Exception as err:
        return JSONResponse(
            {"status": "error", "action": "merge_failed", "error": str(err), "backup": str(backup_path)},
            status_code=500,
        )


async def batch_merge_ops_duplicates(request: Request) -> JSONResponse:
    """Batch merge all eligible duplicate clusters across the profile database."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.exists():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    try:
        body = await request.json() if request.method == "POST" else {}
    except Exception:
        body = {}

    hours = int(body.get("hours", 0))
    threshold = float(body.get("threshold", 0.72))
    execute = bool(body.get("execute", False))

    plans = compute_eligible_merge_plans(db_path, hours=hours, threshold=threshold)
    total_merges = sum(len(p["merges"]) for p in plans)

    if not execute:
        return JSONResponse({
            "mode": "dry_run",
            "profile": profile_id,
            "total_merge_plans": len(plans),
            "total_duplicates_to_merge": total_merges,
            "plans": plans,
        })

    backup_path = create_safety_backup(db_path, tag="batch_merge")
    executed_merges: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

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
            _refresh_semantic_vector(db_path, c_id)
        except Exception as exc:
            errors.append({"canonical": c_id, "merges": m_ids, "error": str(exc)})

    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    fk_check = c.execute("PRAGMA foreign_key_check").fetchall()
    integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
    total_inc = c.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    conn.close()

    return JSONResponse({
        "status": "success" if not errors else "partial_success",
        "action": "batch_merge_executed",
        "profile": profile_id,
        "backup_created": str(backup_path),
        "total_plans_executed": len(executed_merges),
        "total_duplicates_merged": sum(len(x["merged_ids"]) for x in executed_merges),
        "errors_count": len(errors),
        "errors": errors,
        "foreign_key_errors": len(fk_check),
        "integrity_check": integrity,
        "total_incidents_remaining": total_inc,
        "executed_plans": executed_merges,
    })


async def clean_ops_roundup(request: Request) -> JSONResponse:
    """Purge false-positive aggregate roundup report and mark its observations as excluded."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.exists():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)

    inc_id = body.get("incident_id")
    if not inc_id:
        return JSONResponse({"error": "incident_id is required"}, status_code=400)

    msg_id = body.get("message_id")
    reason = str(body.get("reason", "aggregate_roundup_report"))
    execute = bool(body.get("execute", False))

    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    row = c.execute("SELECT incident_id, identity_json, first_seen_at FROM incidents WHERE incident_id = ?", (inc_id,)).fetchone()
    if not row:
        conn.close()
        return JSONResponse({"error": f"Incident '{inc_id}' not found"}, status_code=404)

    obs_msgs = [r[0] for r in c.execute("SELECT message_id FROM observations WHERE incident_id = ?", (inc_id,)).fetchall()]
    src_msgs = [r[0] for r in c.execute("SELECT message_id FROM incident_sources WHERE incident_id = ?", (inc_id,)).fetchall()]
    all_msgs = sorted(set(obs_msgs + src_msgs))
    if msg_id and msg_id not in all_msgs:
        all_msgs.append(msg_id)
    conn.close()

    # DRY RUN
    if not execute:
        return JSONResponse({
            "mode": "dry_run",
            "status": "preview",
            "profile": profile_id,
            "incident_to_delete": inc_id,
            "identities": json.loads(row[1] or "[]"),
            "messages_to_exclude": all_msgs,
            "exclusion_reason": reason,
        })

    # EXECUTE CLEANUP
    backup_path = create_safety_backup(db_path, tag="clean_roundup")
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    try:
        c.execute("PRAGMA foreign_keys = ON")
        c.execute("BEGIN IMMEDIATE")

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

        for mid in all_msgs:
            c.execute(
                """
                UPDATE observations
                SET incident_id = NULL,
                    decision = 'excluded',
                    audit_json = json_set(audit_json, '$.decision_kind', 'excluded', '$.reason_codes', json(?))
                WHERE message_id = ?
                """,
                (json.dumps([reason]), mid),
            )
            c.execute(
                """
                UPDATE observation_rule_decisions
                SET incident_id = NULL,
                    decision_kind = 'excluded',
                    matched_rule_ids = '[]'
                WHERE message_id = ?
                """,
                (mid,),
            )

        conn.commit()
        conn.close()

        return JSONResponse({
            "status": "success",
            "action": "clean_roundup_executed",
            "profile": profile_id,
            "deleted_incident": inc_id,
            "excluded_messages": all_msgs,
            "reason": reason,
            "backup_created": str(backup_path),
        })
    except Exception as err:
        conn.rollback()
        conn.close()
        return JSONResponse(
            {"status": "error", "action": "clean_roundup_failed", "error": str(err), "backup": str(backup_path)},
            status_code=500,
        )


async def review_ops_uncertain(request: Request) -> JSONResponse:
    """Scan uncertain observations for promotion candidates or mergeable intelligence."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.exists():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    hours_str = request.query_params.get("hours", "0")
    limit_str = request.query_params.get("limit", "20")
    try:
        hours = max(0, int(hours_str))
    except ValueError:
        hours = 0
    try:
        limit = max(1, min(int(limit_str), 100))
    except ValueError:
        limit = 20

    candidates = scan_uncertain_observations(db_path, hours=hours, limit=limit)
    return JSONResponse({
        "status": "ok",
        "profile": profile_id,
        "count": len(candidates),
        "candidates": candidates,
    })


async def promote_ops_observation(request: Request) -> JSONResponse:
    """Promote an unassigned or uncertain observation directly into a verified incident."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.exists():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)

    mid = body.get("message_id")
    if mid is None:
        return JSONResponse({"error": "message_id is required"}, status_code=400)
    try:
        mid = int(mid)
    except ValueError:
        return JSONResponse({"error": "message_id must be an integer"}, status_code=400)

    execute = bool(body.get("execute", False))
    target_inc_id = body.get("incident_id")

    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    obs_row = c.execute(
        "SELECT message_id, incident_id, features_json, decision, audit_json FROM observations WHERE message_id = ?",
        (mid,),
    ).fetchone()
    if not obs_row:
        conn.close()
        return JSONResponse({"error": f"Observation with message_id {mid} not found"}, status_code=404)

    _, existing_inc_id, feat_str, decision, audit_str = obs_row
    if existing_inc_id:
        conn.close()
        return JSONResponse({"error": f"Message {mid} is already linked to incident '{existing_inc_id}'"}, status_code=409)

    if not target_inc_id:
        target_inc_id = f"inc-{str(mid).zfill(6)}"
        if c.execute("SELECT 1 FROM incidents WHERE incident_id = ?", (target_inc_id,)).fetchone():
            target_inc_id = f"inc-{str(mid).zfill(6)}-promoted"

    features = json.loads(feat_str) if feat_str else {}
    audit = json.loads(audit_str) if audit_str else {}
    conn.close()

    event_time = (
        features.get("event_time")
        or audit.get("published_at")
        or audit.get("event_time")
        or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    )
    canonical_url = audit.get("canonical_url") or f"https://t.me/c/1640733377/{mid}"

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

    if not execute:
        return JSONResponse({
            "mode": "dry_run",
            "status": "preview",
            "profile": profile_id,
            "message_id": mid,
            "target_incident_id": target_inc_id,
            "first_seen_at": event_time,
            "last_seen_at": event_time,
            "identities": idents,
            "facts_count": len(facts),
            "canonical_url": canonical_url,
        })

    backup_path = create_safety_backup(db_path, tag="promote")
    try:
        res = promote_observation(db_path, mid, target_inc_id)
        res["profile"] = profile_id
        res["backup_created"] = str(backup_path)
        return JSONResponse(res)
    except Exception as err:
        return JSONResponse(
            {"status": "error", "action": "promote_failed", "error": str(err), "backup": str(backup_path)},
            status_code=500,
        )


async def reset_ops_checkpoint(request: Request) -> JSONResponse:
    """Reset checkpoint to latest or specified message ID."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.exists():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        body = {}

    to_target = str(body.get("to", "latest"))
    execute = bool(body.get("execute", False))

    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    curr_cp = c.execute("SELECT message_id FROM checkpoint LIMIT 1").fetchone()
    old_id = curr_cp[0] if curr_cp else 0
    max_msg = c.execute("SELECT MAX(message_id) FROM observations").fetchone()[0] or 0

    target_id = max_msg if to_target == "latest" else int(to_target)

    if not execute:
        conn.close()
        return JSONResponse({
            "mode": "dry_run",
            "status": "preview",
            "profile": profile_id,
            "current_checkpoint": old_id,
            "target_checkpoint": target_id,
            "max_observed_message": max_msg,
        })

    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    c.execute("UPDATE checkpoint SET message_id = ?, updated_at = ?", (target_id, now_iso))
    conn.commit()
    conn.close()

    return JSONResponse({
        "status": "success",
        "action": "checkpoint_reset",
        "profile": profile_id,
        "previous_checkpoint": old_id,
        "new_checkpoint": target_id,
        "updated_at": now_iso,
    })


async def vacuum_ops_database(request: Request) -> JSONResponse:
    """Vacuum and optimize SQLite database with storage metrics."""
    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.exists():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    try:
        body = await request.json() if request.method == "POST" else {}
    except Exception:
        body = {}

    execute = bool(body.get("execute", False))
    size_before = db_path.stat().st_size

    if not execute:
        return JSONResponse({
            "mode": "dry_run",
            "status": "preview",
            "profile": profile_id,
            "db_path": str(db_path),
            "size_bytes": size_before,
            "size_mb": round(size_before / (1024 * 1024), 2),
        })

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA optimize")
    conn.execute("VACUUM")
    conn.close()

    size_after = db_path.stat().st_size
    return JSONResponse({
        "status": "success",
        "action": "vacuum_executed",
        "profile": profile_id,
        "size_before_mb": round(size_before / (1024 * 1024), 2),
        "size_after_mb": round(size_after / (1024 * 1024), 2),
        "saved_bytes": max(0, size_before - size_after),
    })


async def publish_ops_morning_digest(request: Request) -> JSONResponse:
    """Compile and optionally publish the 08:00 AM threat intelligence digest."""
    import aiohttp

    from mbi.adapters.publishing.telegram import create_telegram_notifier
    from mbi.adapters.state.morning_digest import PublishMorningDigestUseCase

    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.is_file():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    try:
        body = await request.json() if request.method == "POST" else {}
    except Exception:
        body = {}

    execute = bool(body.get("execute", False))
    hours = int(body.get("hours", 0))
    days = int(body.get("days", 0))

    use_case = PublishMorningDigestUseCase(db_path)
    start_time = None
    end_time = None
    if hours > 0:
        end_time = datetime.now()
        start_time = end_time - timedelta(hours=hours)
    elif days > 0:
        end_time = datetime.now()
        start_time = end_time - timedelta(days=days)

    report = use_case.compile_digest(start_time=start_time, end_time=end_time)
    html_chunks = use_case.render_telegram_html(report)

    if not execute:
        return JSONResponse({
            "mode": "dry_run",
            "profile": profile_id,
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
                    "summary": v.summary[:120],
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
                    "summary": c.summary[:120],
                }
                for c in report.campaigns
            ],
            "telegram_html_chunks_count": len(html_chunks),
            "sample_chunk": html_chunks[0] if html_chunks else "",
        })

    cfg = _get_telegram_notifier(profile_id)
    timeout = aiohttp.ClientTimeout(total=60.0)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        notifier = create_telegram_notifier(cfg, http=http)
        await use_case.execute(notifier, start_time=start_time, end_time=end_time)

    return JSONResponse({
        "status": "success",
        "action": "morning_digest_published",
        "profile": profile_id,
        "window": f"{report.start_time} -> {report.end_time}",
        "total_incidents": report.total_incidents,
        "total_sources": report.total_sources,
        "vulnerabilities_count": len(report.vulnerabilities),
        "campaigns_count": len(report.campaigns),
    })


async def publish_ops_evening_digest(request: Request) -> JSONResponse:
    """Compile and optionally publish the 18:00 PM threat intelligence digest."""
    import aiohttp

    from mbi.adapters.publishing.telegram import create_telegram_notifier
    from mbi.adapters.state.evening_digest import PublishEveningDigestUseCase

    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.is_file():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    try:
        body = await request.json() if request.method == "POST" else {}
    except Exception:
        body = {}

    execute = bool(body.get("execute", False))
    hours = int(body.get("hours", 0))
    days = int(body.get("days", 0))

    use_case = PublishEveningDigestUseCase(db_path)
    start_time = None
    end_time = None
    if hours > 0:
        end_time = datetime.now()
        start_time = end_time - timedelta(hours=hours)
    elif days > 0:
        end_time = datetime.now()
        start_time = end_time - timedelta(days=days)

    report = use_case.compile_digest(start_time=start_time, end_time=end_time)
    html_chunks = use_case.render_telegram_html(report)

    if not execute:
        return JSONResponse({
            "mode": "dry_run",
            "profile": profile_id,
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
        })

    cfg = _get_telegram_notifier(profile_id)
    timeout = aiohttp.ClientTimeout(total=60.0)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        notifier = create_telegram_notifier(cfg, http=http)
        await use_case.execute(notifier, start_time=start_time, end_time=end_time)

    return JSONResponse({
        "status": "success",
        "action": "evening_digest_published",
        "profile": profile_id,
        "window": f"{report.start_time} -> {report.end_time}",
        "total_incidents": report.total_incidents,
        "total_sources": report.total_sources,
        "vulnerabilities_count": len(report.vulnerabilities),
        "campaigns_count": len(report.campaigns),
    })


async def test_ops_alert(request: Request) -> JSONResponse:
    """Preview or dispatch a realtime flash alert or event update."""
    import aiohttp

    from mbi.adapters.publishing.telegram import create_telegram_notifier
    from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
    from mbi.application.publishing.realtime_alert import (
        PublishRealtimeIncidentAlertUseCase,
        RealtimeIncidentAlert,
    )

    profile_id = request.path_params.get("profile_id", "mti")
    db_path = get_profile_db_path(profile_id)
    if not db_path.is_file():
        return JSONResponse({"error": f"Database not found at {db_path}"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)

    inc_id = body.get("incident_id")
    if not inc_id:
        return JSONResponse({"error": "incident_id is required"}, status_code=400)

    alert_type = str(body.get("type", "new"))
    execute = bool(body.get("execute", False))
    reply_to = body.get("reply_to")

    detail = get_incident_detail(db_path, inc_id)
    if not detail:
        return JSONResponse({"error": f"Incident '{inc_id}' not found"}, status_code=404)

    facts = detail.get("current_facts", [])
    identities = detail.get("identity_keys", [])
    sources = detail.get("sources", [])
    source_url = sources[0].get("canonical_url") if sources else None
    title = identities[0] if identities else f"Sự cố {inc_id}"

    use_case = PublishRealtimeIncidentAlertUseCase()
    matched_rules = list(dict.fromkeys(
        r for o in detail.get("observations", []) for r in o.get("matched_rule_ids", []) if r
    ))

    if alert_type in ("new", "emergency"):
        alert = use_case.evaluate_new_incident(
            incident_id=inc_id,
            facts=facts,
            identities=identities,
            source_link=source_url,
            title=title,
            rules_matched=matched_rules,
        )
        html_text = use_case.render_html(alert)
        if not execute:
            return JSONResponse({
                "mode": "dry_run",
                "alert_type": "new_incident_alert",
                "incident_id": inc_id,
                "category": alert.category,
                "summary": alert.summary,
                "html_preview": html_text,
            })

        tracker = SQLiteAlertTracker(db_path) if db_path else None
        cfg = _get_telegram_notifier(profile_id)
        timeout = aiohttp.ClientTimeout(total=30.0)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            notifier = create_telegram_notifier(cfg, http=http)
            await use_case.execute(alert, notifier, tracker=tracker)

        return JSONResponse({
            "status": "success",
            "action": "new_incident_alert_published",
            "incident_id": inc_id,
            "category": alert.category,
        })

    # Update alert
    substantive_facts = [
        f for f in facts
        if str(f.get("type", "")).lower() not in ("affected_product", "affected_products", "vendor")
    ]
    new_facts = substantive_facts if substantive_facts else facts
    prev_facts = [f for f in facts if f not in new_facts]
    alert = use_case.evaluate_update(
        incident_id=inc_id,
        previous_facts=prev_facts,
        new_facts=new_facts,
        identities=identities,
        source_link=source_url,
        title=title,
    )
    if not alert:
        alert = RealtimeIncidentAlert(
            incident_id=inc_id,
            is_new=False,
            category="update",
            summary="Cập nhật bản vá chính thức và các biện pháp giảm thiểu từ nhà cung cấp.",
            source_link=source_url,
        )

    tracker = SQLiteAlertTracker(db_path) if db_path else None
    reply_id = reply_to or (tracker.get_initial_alert_message_id(inc_id) if tracker else None)
    html_text = use_case.render_html(alert)

    if not execute:
        return JSONResponse({
            "mode": "dry_run",
            "alert_type": "incident_update_alert",
            "incident_id": inc_id,
            "reply_to_message_id": reply_id,
            "summary": alert.summary,
            "html_preview": html_text,
        })

    cfg = _get_telegram_notifier(profile_id)
    timeout = aiohttp.ClientTimeout(total=30.0)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        notifier = create_telegram_notifier(cfg, http=http)
        await use_case.execute(alert, notifier, reply_to_message_id=reply_id, tracker=tracker)

    return JSONResponse({
        "status": "success",
        "action": "incident_update_published",
        "incident_id": inc_id,
        "reply_to_message_id": reply_id,
        "summary": alert.summary,
    })
