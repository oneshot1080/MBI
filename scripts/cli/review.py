from __future__ import annotations

from .base import (
    UTC,
    argparse,
    auto_merge_eligible_uncertain,
    create_safety_backup,
    datetime,
    get_profile_db_path,
    json,
    output_result,
    promote_observation,
    prune_non_security_uncertain_noise,
    scan_uncertain_observations,
    sqlite3,
)


def cmd_review_uncertain(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    if getattr(args, "merge_eligible", False):
        execute = getattr(args, "execute", False)
        summary = auto_merge_eligible_uncertain(db_path, profile=args.profile, execute=execute)
        title = (
            "UNCERTAIN OBSERVATIONS MERGE EXECUTION COMPLETED"
            if execute
            else "UNCERTAIN OBSERVATIONS MERGE PREVIEW (DRY-RUN)"
        )
        output_result(summary, as_json=args.json, title=title)
        return

    hours = getattr(args, "hours", 0) or (getattr(args, "days", 0) * 24)
    candidates = scan_uncertain_observations(db_path, hours=hours, limit=args.limit)

    output_result({
        "status": "ok",
        "profile": args.profile,
        "count": len(candidates),
        "candidates": candidates,
    }, as_json=args.json, title="UNCERTAIN OBSERVATIONS RADAR (POTENTIAL INCIDENTS)")

def cmd_prune_uncertain(args: argparse.Namespace) -> None:
    db_path = get_profile_db_path(args.profile)
    if not db_path.exists():
        output_result({"status": "error", "message": f"DB not found at {db_path}"}, as_json=args.json)
        return

    execute = getattr(args, "execute", False)
    res = prune_non_security_uncertain_noise(db_path, profile=args.profile, execute=execute)
    title = (
        "PRUNE UNCERTAIN NOISE COMPLETED"
        if execute
        else "PRUNE UNCERTAIN NOISE PREVIEW (DRY-RUN)"
    )
    output_result(res, as_json=args.json, title=title)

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
