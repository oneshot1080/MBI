from __future__ import annotations

from .base import (
    _get_telegram_notifier,
    argparse,
    datetime,
    get_incident_detail,
    get_profile_db_path,
    output_result,
    timedelta,
)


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
