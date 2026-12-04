from __future__ import annotations

from .base import (
    _execute_batch_merge,
    _load_incidents_meta,
    _scan_clusters_by_similarity,
    _update_incident_semantic_vector,
    argparse,
    compute_eligible_merge_plans,
    create_safety_backup,
    get_profile_db_path,
    json,
    merge_incidents,
    output_result,
    sqlite3,
)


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
