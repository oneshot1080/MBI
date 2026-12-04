from __future__ import annotations

from .base import (
    PROJECT_ROOT,
    UTC,
    Any,
    Path,
    _resolve_profile_session_file,
    argparse,
    datetime,
    get_profile_db_path,
    json,
    os,
    output_result,
    sqlite3,
)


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

def cmd_fetch_sample(args: argparse.Namespace) -> None:
    import asyncio
    import shutil
    import tempfile
    from collections import Counter

    from mbi.adapters.source.telegram import TelegramMessageSource
    from mbi.configuration.models import TelegramProviderConfig
    from scripts.data.export_unread import load_environment

    limit = max(1, min(int(args.limit), 500))
    env = load_environment(PROJECT_ROOT / ".env", os.environ)
    prefix = args.profile.upper().replace("-", "_")
    source_channel = (
        env.get(f"{prefix}_SOURCE_CHANNEL")
        or env.get("MTI_SOURCE_CHANNEL")
        or ""
    )
    if not source_channel:
        raise ValueError(f"Missing {prefix}_SOURCE_CHANNEL in environment or .env")

    session_src = _resolve_profile_session_file(args.profile)

    async def _fetch() -> tuple[Any, ...]:
        with tempfile.TemporaryDirectory(prefix="mbi-fetch-") as tmp_dir:
            session_copy = Path(tmp_dir) / "readonly.session"
            shutil.copy2(session_src, session_copy)
            cfg = TelegramProviderConfig(
                api_id=int(env["MTI_API_ID"]),
                api_hash=env["MTI_API_HASH"],
                session=session_copy,
                source_channel=source_channel,
                bot_token=env.get("MTI_BOT_TOKEN", ""),
                destination_chat=0,
            )
            return await TelegramMessageSource(cfg).fetch_recent(limit)

    messages = asyncio.run(_fetch())
    records = [
        {
            "id": m.id,
            "timestamp": m.timestamp.isoformat() if m.timestamp else None,
            "url": m.url,
            "media_type": m.media_type,
            "reply_to_id": m.reply_to_id,
            "forwarded_from": m.forwarded_from,
            "text": m.text,
            "len": len(m.text or ""),
        }
        for m in messages
    ]

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    result: dict[str, Any] = {
        "status": "ok",
        "profile": args.profile,
        "count": len(records),
        "id_range": f"{records[0]['id']}..{records[-1]['id']}" if records else "none",
        "saved_to": str(args.output) if args.output else None,
    }

    if args.preprocess and messages:
        import tomllib

        from mbi.application.x_preprocess import extract_catalog_terms, preprocess_batch

        catalog_terms: frozenset[str] = frozenset()
        rules_file = PROJECT_ROOT / "config" / "profiles" / args.profile / "rules.toml"
        if rules_file.is_file():
            rules_doc = tomllib.loads(rules_file.read_text(encoding="utf-8"))
            catalogs = rules_doc.get("rules", {}).get("catalogs", {})
            if isinstance(catalogs, dict):
                catalog_terms = extract_catalog_terms(catalogs)

        decisions = preprocess_batch(
            messages,
            profile_id=args.profile,
            catalog_terms=catalog_terms,
        )
        result["preprocess_summary"] = {
            "total_atomic_items": len(decisions),
            "split_modes": dict(Counter(d.item.split_mode for d in decisions)),
            "actions": dict(Counter(d.action for d in decisions)),
            "reasons": dict(Counter(d.reason for d in decisions)),
            "unique_clusters": len({d.dedup_cluster_id for d in decisions}),
        }

    if args.json:
        result["messages"] = records
    else:
        result["previews"] = [
            {"id": r["id"], "len": r["len"], "text_preview": r["text"][:100].replace("\n", " ")}
            for r in records[:10]
        ]

    output_result(result, as_json=args.json, title="TELEGRAM SAMPLE FETCH")
