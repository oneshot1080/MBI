from __future__ import annotations

from .base import (
    UTC,
    Any,
    argparse,
    datetime,
    get_incident_detail,
    get_profile_db_path,
    json,
    output_result,
    sqlite3,
    timedelta,
    urllib,
)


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
        "api_analyzer": True,
    }

    output_result(health_data, as_json=args.json, title="MBI SYSTEM HEALTH STATUS")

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
