"""Incident feed and exploration routes for MBI API."""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import sqlite3
import tomllib
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi.adapters.state.profile_paths import resolve_state_dir
from mbi.configuration.discovery import load_profile
from mbi.errors import ConfigError
from ui._lib.incident_feed import load_incident_cards, severity_rank

_LOGGER = logging.getLogger(__name__)
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PROFILES_DIR = _PROJECT_ROOT / "config" / "profiles"
_PAGE_SIZE = 12


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _cursor_key(card: dict[str, object], sort: str) -> tuple[object, ...]:
    if sort == "latest":
        return (str(card.get("last_seen_at", "")), str(card.get("incident_id", "")))
    return (
        severity_rank(str(card.get("severity", "UNKNOWN"))),
        str(card.get("last_seen_at", "")),
        str(card.get("incident_id", "")),
    )


def _encode_cursor(card: dict[str, object], sort: str) -> str:
    return base64.urlsafe_b64encode(json.dumps(_cursor_key(card, sort)).encode()).decode()


def _decode_cursor(value: str) -> tuple[object, ...]:
    try:
        return tuple(json.loads(base64.urlsafe_b64decode(value.encode())))
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("invalid incident cursor") from error


def _source_channel(profile_id: str) -> str | None:
    """Return the configured Telegram source channel without exposing secrets."""
    from mbi.configuration.loader import read_profile_section

    try:
        providers = read_profile_section(_PROFILES_DIR / profile_id, "providers")
        raw = str(providers["telegram"]["source_channel"]).strip()
    except (KeyError, AttributeError):
        return None
    if raw.startswith("${") and raw.endswith("}"):
        return os.environ.get(raw[2:-1])
    return raw or None


def _resolve_profile_database(profile_id: str) -> Path | None:
    """Resolve the database path for a given profile from settings.toml/runtime.toml or state dir."""
    from mbi.configuration.loader import read_profile_section

    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", profile_id):
        return None
    profile_dir = _PROFILES_DIR / profile_id
    if not profile_dir.is_dir():
        return None
    runtime = read_profile_section(profile_dir, "runtime")
    db_val = runtime.get("database")
    if isinstance(db_val, str) and db_val:
        db_path = Path(db_val) if Path(db_val).is_absolute() else (Path.cwd() / db_val).resolve()
        if db_path.is_file():
            return db_path
        proj_path = (_PROJECT_ROOT / db_val).resolve()
        if proj_path.is_file():
            return proj_path
        return None

    # Fallback to local and system state directories
    state_dir = resolve_state_dir("", os.environ)
    candidates = [
        state_dir / profile_id / "state.sqlite",
        state_dir / profile_id / f"{profile_id}-state.sqlite",
        state_dir / f"{profile_id}-state.sqlite",
        Path(f"/var/lib/{profile_id}/{profile_id}-state.sqlite"),
        Path(f"/var/lib/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mbi/{profile_id}/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mbi/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mti-digest/{profile_id}/mti-state.sqlite"),
    ]

    for c in candidates:
        if c.is_file():
            return c

    return None


def _sql_incident_page(
    db_path, profile_id, sort, after, severity_filter, from_time, to_time, unread, search_query=None
):
    from mbi.adapters.state.incident_query import select_incident_page
    from ui._lib.incident_feed import _current_rule_metadata

    try:
        selected = select_incident_page(
            db_path,
            limit=_PAGE_SIZE,
            sort=sort,
            after=after,
            unread=unread,
            severity=severity_filter or None,
            from_time=from_time.isoformat() if from_time else None,
            to_time=to_time.isoformat() if to_time else None,
            current_priorities=_current_rule_metadata(profile_id),
            search=search_query or None,
        )
        cards = load_incident_cards(
            database_path=db_path,
            source_channel=_source_channel(profile_id),
            limit=None,
            profile_id=profile_id,
            incident_ids=tuple(selected["ids"]),
        )
        by_id = {
            card.incident_id: {**asdict(card), **selected["read_state"][card.incident_id]}
            for card in cards
        }
        return JSONResponse(
            {
                "profile_id": profile_id,
                "incidents": [by_id[i] for i in selected["ids"] if i in by_id],
                "total": selected["total"],
                "next_cursor": base64.urlsafe_b64encode(
                    json.dumps(selected["next_key"]).encode()
                ).decode()
                if selected["next_key"]
                else None,
            }
        )
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    except sqlite3.Error:
        return JSONResponse(
            {"error": "Incident query failed; verify state/schema."}, status_code=409
        )


def _legacy_incident_page(
    db_path, profile_id, search_query, severity_filter, sort, after, from_time, to_time, unread
):
    # Load incident cards
    cards = load_incident_cards(
        database_path=db_path,
        source_channel=_source_channel(profile_id),
        limit=None,
        profile_id=profile_id,
    )

    filtered_cards = []
    for c in cards:
        card_dict = asdict(c)
        if db_path:
            from mbi.adapters.state.incident_workflow import unread_state

            try:
                state = unread_state(db_path, c.incident_id)
                card_dict.update({"unread": state["unread"], "change_sequence": state["sequence"]})
            except sqlite3.OperationalError:
                card_dict["unread"] = False
        if unread and not card_dict.get("unread"):
            continue
        seen_at = _timestamp(card_dict["last_seen_at"])
        if from_time and seen_at < from_time:
            continue
        if to_time and seen_at > to_time:
            continue
        # Filter by severity
        if severity_filter:
            target_sev = (
                "unknown" if severity_filter in {"unknown", "chưa xác định"} else severity_filter
            )
            if card_dict.get("severity", "").lower() != target_sev:
                continue

        # Filter by search term
        if search_query:
            profile_data_text = ""
            if isinstance(card_dict.get("profile_data"), dict):
                profile_data_text = " ".join(str(v) for v in card_dict["profile_data"].values())
            searchable_text = " ".join(
                [
                    card_dict.get("incident_id", ""),
                    " ".join(rule.get("id", "") for rule in card_dict.get("matched_rules", ())),
                    " ".join(
                        rule.get("description", "") for rule in card_dict.get("matched_rules", ())
                    ),
                    card_dict.get("threat_actor") or "",
                    " ".join(card_dict.get("malware", ())),
                    card_dict.get("summary", ""),
                    " ".join(card_dict.get("targets", ())),
                    " ".join(card_dict.get("cves", ())),
                    " ".join(card_dict.get("affected_products", ())),
                    profile_data_text,
                ]
            ).lower()
            if search_query not in searchable_text:
                continue

        filtered_cards.append(card_dict)

    if sort == "latest":
        filtered_cards.sort(
            key=lambda card: (card["last_seen_at"], card["incident_id"]), reverse=True
        )
    else:
        filtered_cards.sort(
            key=lambda card: (
                severity_rank(card["severity"]),
                card["last_seen_at"],
                card["incident_id"],
            ),
            reverse=False,
        )
        filtered_cards.sort(key=lambda card: card["last_seen_at"], reverse=True)
        filtered_cards.sort(key=lambda card: severity_rank(card["severity"]))
    if after:
        try:
            start = next(
                index + 1
                for index, card in enumerate(filtered_cards)
                if _cursor_key(card, sort) == after
            )
        except StopIteration:
            return JSONResponse(
                {"error": "incident cursor is no longer available"}, status_code=400
            )
    else:
        start = 0
    page = filtered_cards[start : start + _PAGE_SIZE]
    return JSONResponse(
        {
            "profile_id": profile_id,
            "incidents": page,
            "total": len(filtered_cards),
            "next_cursor": _encode_cursor(page[-1], sort)
            if start + _PAGE_SIZE < len(filtered_cards)
            else None,
        }
    )


async def list_incidents(request: Request) -> JSONResponse:
    """Query incidents strictly scoped to the profile given in path parameters."""
    profile_id = request.path_params.get("profile_id")
    if not profile_id:
        return JSONResponse({"error": "Profile ID is required in URL path"}, status_code=400)

    try:
        load_profile(_PROFILES_DIR, profile_id)
    except ConfigError:
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)

    search_query = request.query_params.get("search", "").strip().lower()
    severity_filter = request.query_params.get("severity", "").strip().lower()
    sort = request.query_params.get("sort", "severity")
    cursor = request.query_params.get("cursor", "")
    try:
        if sort not in {"severity", "latest"}:
            raise ValueError("sort must be severity or latest")
        from_time = (
            _timestamp(request.query_params["from"]) if "from" in request.query_params else None
        )
        to_time = _timestamp(request.query_params["to"]) if "to" in request.query_params else None
        if from_time and to_time and from_time > to_time:
            raise ValueError("from must not be after to")
        after = _decode_cursor(cursor) if cursor else None
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)

    db_path = _resolve_profile_database(profile_id)
    unread_only = request.query_params.get("unread") in {"true", "1"}
    from starlette.concurrency import run_in_threadpool

    if db_path:
        return await run_in_threadpool(
            _sql_incident_page,
            db_path,
            profile_id,
            sort,
            after,
            severity_filter,
            from_time,
            to_time,
            unread_only,
            search_query=search_query,
        )

    return await run_in_threadpool(
        _legacy_incident_page,
        db_path,
        profile_id,
        search_query,
        severity_filter,
        sort,
        after,
        from_time,
        to_time,
        unread_only,
    )


async def get_incident(request: Request) -> JSONResponse:
    """Fetch full incident detail with observations, sources, and revisions."""
    profile_id = request.path_params.get("profile_id")
    incident_id = request.path_params.get("incident_id")
    if not profile_id or not incident_id:
        return JSONResponse({"error": "Profile ID and incident ID are required"}, status_code=400)

    db_path = _resolve_profile_database(profile_id)
    if not db_path or not db_path.is_file():
        return JSONResponse({"error": "Database not found for profile"}, status_code=404)

    from starlette.concurrency import run_in_threadpool
    from mbi.adapters.state.incident_management import get_incident_detail
    from mbi.adapters.state.incident_workflow import resolve_redirect, unread_state

    def _load_detail() -> dict[str, object] | None:
        resolved_id = incident_id
        try:
            resolved_id = resolve_redirect(db_path, resolved_id)
        except sqlite3.OperationalError:
            pass  # Legacy schema has no redirects yet.
        # Capture before rendering: a concurrent update must stay unread until displayed.
        try:
            read_state = unread_state(db_path, resolved_id)
        except sqlite3.OperationalError:
            read_state = {"sequence": 0, "read_sequence": 0, "unread": False}
        detail_obj = get_incident_detail(db_path, resolved_id)
        if detail_obj is None:
            return None
        detail_obj["read_state"] = read_state
        return detail_obj

    detail = await run_in_threadpool(_load_detail)
    if detail is None:
        return JSONResponse({"error": f"Incident '{incident_id}' not found"}, status_code=404)
    return JSONResponse(detail)


async def api_merge_incidents(request: Request) -> JSONResponse:
    """Merge multiple incidents into a canonical incident."""
    profile_id = request.path_params.get("profile_id")
    if not profile_id:
        return JSONResponse({"error": "Profile ID is required"}, status_code=400)

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)

    if not isinstance(payload, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)
    canonical_id = payload.get("canonical_id")
    merge_ids = payload.get("merge_ids", [])
    if not canonical_id or not isinstance(merge_ids, list) or not merge_ids:
        return JSONResponse(
            {"error": "canonical_id (str) and merge_ids (list) are required"}, status_code=400
        )

    db_path = _resolve_profile_database(profile_id)
    if not db_path or not db_path.is_file():
        return JSONResponse({"error": "Database not found for profile"}, status_code=404)

    from starlette.concurrency import run_in_threadpool

    from mbi.adapters.state.checkpoint import FilesystemRunLock
    from mbi.adapters.state.incident_management import get_profile_lock_path
    from mbi.adapters.state.incident_workflow import apply_operation

    def _do_merge() -> dict[str, object]:
        with FilesystemRunLock(get_profile_lock_path(profile_id, db_path=db_path)):
            return apply_operation(
                db_path,
                "merge",
                {"canonical_id": canonical_id, "merge_ids": merge_ids},
                version=payload.get("version"),
                reason=payload.get("reason"),
            )

    try:
        res = await run_in_threadpool(_do_merge)
        return JSONResponse(res)
    except Exception as err:
        return JSONResponse({"error": str(err)}, status_code=409 if "changed" in str(err) else 400)


async def api_split_incident(request: Request) -> JSONResponse:
    """Split specified observations from an incident into a new incident."""
    profile_id = request.path_params.get("profile_id")
    if not profile_id:
        return JSONResponse({"error": "Profile ID is required"}, status_code=400)

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)

    if not isinstance(payload, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)
    incident_id = payload.get("incident_id")
    observation_ids = payload.get("observation_ids", [])
    new_incident_id = payload.get("new_incident_id")

    if not incident_id or not isinstance(observation_ids, list) or not observation_ids:
        return JSONResponse(
            {"error": "incident_id (str) and observation_ids (list[int]) are required"},
            status_code=400,
        )

    db_path = _resolve_profile_database(profile_id)
    if not db_path or not db_path.is_file():
        return JSONResponse({"error": "Database not found for profile"}, status_code=404)

    from starlette.concurrency import run_in_threadpool

    from mbi.adapters.state.checkpoint import FilesystemRunLock
    from mbi.adapters.state.incident_management import get_profile_lock_path
    from mbi.adapters.state.incident_workflow import apply_operation

    def _do_split() -> dict[str, object]:
        with FilesystemRunLock(get_profile_lock_path(profile_id, db_path=db_path)):
            return apply_operation(
                db_path,
                "split",
                {
                    "incident_id": incident_id,
                    "observation_ids": observation_ids,
                    "new_incident_id": new_incident_id,
                },
                version=payload.get("version"),
                reason=payload.get("reason"),
            )

    try:
        res = await run_in_threadpool(_do_split)
        return JSONResponse(res)
    except Exception as err:
        return JSONResponse({"error": str(err)}, status_code=409 if "changed" in str(err) else 400)


def _resolve_telegram_notifier_config(profile_id: str) -> Any:
    """Resolve TelegramNotifierConfig from providers.toml or profile-prefixed env vars."""
    from mbi.adapters.publishing.telegram import TelegramNotifierConfig

    env_vars = dict(os.environ)
    env_file = _PROJECT_ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env_vars.setdefault(k.strip(), v.strip())

    def _expand(raw: str | None) -> str:
        text = str(raw or "").strip()
        if text.startswith("${") and text.endswith("}"):
            return str(env_vars.get(text[2:-1], "") or "").strip()
        return text

    bot_token = ""
    chat_id = ""
    from mbi.configuration.loader import read_profile_section

    tg = read_profile_section(_PROFILES_DIR / profile_id, "providers").get("telegram", {})
    if isinstance(tg, dict):
        bot_token = _expand(tg.get("bot_token"))
        chat_id = _expand(tg.get("destination_chat"))

    env_prefix = profile_id.upper().replace("-", "_")
    if not bot_token:
        bot_token = str(env_vars.get(f"{env_prefix}_BOT_TOKEN", "") or "").strip()
    if not chat_id:
        chat_id = str(env_vars.get(f"{env_prefix}_DESTINATION_CHAT", "") or "").strip()

    if not (bot_token and chat_id):
        raise ValueError(
            f"Missing Telegram bot_token or destination_chat for profile '{profile_id}'"
        )
    return TelegramNotifierConfig(bot_token=bot_token, destination_chat=chat_id)


def _create_review_telegram_notifier(cfg: Any, http: Any) -> Any:
    """Factory wrapper for Telegram notifier creation (patchable in tests)."""
    from mbi.adapters.publishing.telegram import create_telegram_notifier

    return create_telegram_notifier(cfg, http=http)


async def dispatch_review_telegram_alert(
    profile_id: str,
    db_path: Path,
    incident_id: str,
    *,
    message_id: int,
    is_new: bool,
    skip_if_already_sent: bool = False,
) -> dict[str, Any]:
    """Immediately broadcast a newly approved/linked review queue item to Telegram."""
    import aiohttp

    from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
    from mbi.adapters.state.incident_management import get_incident_detail
    from mbi.application.publishing.realtime_alert import (
        PublishRealtimeIncidentAlertUseCase,
        RealtimeIncidentAlert,
    )

    # Guard against accidental real Telegram sends during automated pytest runs
    # unless the caller explicitly monkeypatched _create_review_telegram_notifier.
    if (
        os.environ.get("PYTEST_CURRENT_TEST")
        and getattr(_create_review_telegram_notifier, "__module__", "") == __name__
        and not os.environ.get("MBI_ALLOW_TEST_TELEGRAM_SEND")
    ):
        return {
            "sent": False,
            "skipped": True,
            "reason": "test_environment",
            "incident_id": incident_id,
        }

    try:
        tracker = SQLiteAlertTracker(db_path)
        if is_new and skip_if_already_sent and tracker.get_initial_alert_message_id(incident_id) is not None:
            return {
                "sent": False,
                "skipped": True,
                "reason": "already_published",
                "incident_id": incident_id,
            }

        detail = get_incident_detail(db_path, incident_id)
        if not detail:
            return {
                "sent": False,
                "incident_id": incident_id,
                "error": f"Incident '{incident_id}' not found",
            }

        # Load the approved observation's own features/audit for accurate update delta & source link
        obs_features: dict[str, Any] = {}
        obs_audit: dict[str, Any] = {}
        obs_raw_url: str | None = None
        try:
            conn = sqlite3.connect(db_path)
            row = conn.execute(
                "SELECT features_json, audit_json FROM observations WHERE message_id = ?",
                (int(message_id),),
            ).fetchone()
            if row:
                obs_features = json.loads(row[0] or "{}") if row[0] else {}
                obs_audit = json.loads(row[1] or "{}") if row[1] else {}
            try:
                raw_row = conn.execute(
                    "SELECT canonical_url FROM raw_messages WHERE message_id = ?",
                    (int(message_id),),
                ).fetchone()
                if raw_row and raw_row[0]:
                    obs_raw_url = str(raw_row[0])
            except sqlite3.OperationalError:
                pass
            conn.close()
        except Exception:
            pass

        sources = detail.get("sources", []) or []
        source_url = (
            obs_audit.get("canonical_url")
            or obs_raw_url
            or (sources[0].get("canonical_url") if sources else None)
        )
        facts = detail.get("current_facts", []) or []
        identities = detail.get("identity_keys", []) or []
        obs_summary = str(
            obs_features.get("summary")
            or obs_features.get("summary_vi")
            or obs_audit.get("summary")
            or ""
        ).strip()
        title = obs_summary or (identities[0] if identities else f"Sự cố {incident_id}")

        matched_rules = list(
            dict.fromkeys(
                [
                    *(r for r in (obs_features.get("matched_rule_ids") or ()) if r),
                    *(r for r in (obs_features.get("identity_by_rule") or {}).keys() if r),
                    *(
                        r
                        for o in (detail.get("observations") or [])
                        for r in (o.get("matched_rule_ids") or [])
                        if r
                    ),
                ]
            )
        )

        use_case = PublishRealtimeIncidentAlertUseCase()
        features_list = [obs_features] if obs_features else None

        if is_new:
            alert = use_case.evaluate_new_incident(
                incident_id=incident_id,
                facts=facts,
                identities=identities,
                source_link=source_url,
                title=title,
                features_list=features_list,
                rules_matched=matched_rules,
            )
        else:
            obs_facts = [f for f in (obs_features.get("facts") or []) if isinstance(f, dict)]
            new_facts = obs_facts
            new_keys = {
                (str(f.get("type", "")).strip().lower(), " ".join(str(f.get("value", "")).strip().split()))
                for f in new_facts
            }
            prev_facts = [
                f
                for f in facts
                if (
                    str(f.get("type", "")).strip().lower(),
                    " ".join(str(f.get("value", "")).strip().split()),
                )
                not in new_keys
            ]
            pub_texts = tracker.get_published_texts(incident_id)
            fallback_new = use_case.evaluate_new_incident(
                incident_id=incident_id,
                facts=facts,
                identities=identities,
                source_link=source_url,
                title=obs_summary or title,
                features_list=features_list,
                rules_matched=matched_rules,
            )
            age_hours = 0.0
            try:
                first_dt = _timestamp(str(detail.get("first_seen_at") or ""))
                last_dt = _timestamp(str(detail.get("last_seen_at") or ""))
                age_hours = max(0.0, (last_dt - first_dt).total_seconds() / 3600.0)
            except Exception:
                age_hours = 0.0
            alert = use_case.evaluate_update(
                incident_id=incident_id,
                previous_facts=prev_facts,
                new_facts=new_facts,
                identities=identities,
                source_link=source_url,
                title=obs_summary or title,
                features_list=features_list,
                published_texts=pub_texts,
                fallback_new_alert=fallback_new,
                incident_age_hours=age_hours,
            )
            if alert is None:
                return {
                    "sent": False,
                    "skipped": True,
                    "reason": "no_material_delta",
                    "incident_id": incident_id,
                }

        cfg = _resolve_telegram_notifier_config(profile_id)
        timeout = aiohttp.ClientTimeout(total=30.0)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            notifier = _create_review_telegram_notifier(cfg, http)
            sent_ok = await use_case.execute(alert, notifier, tracker=tracker)

        return {
            "sent": bool(sent_ok),
            "incident_id": incident_id,
            "alert_type": "new" if is_new else "update",
            "category": alert.category,
        }
    except Exception as exc:
        _LOGGER.warning(
            "[review_alert] Failed to broadcast approved message #%s (incident=%s): %s",
            message_id,
            incident_id,
            exc,
        )
        return {
            "sent": False,
            "incident_id": incident_id,
            "error": str(exc),
        }


async def incident_workflow(request: Request) -> JSONResponse:
    """Profile-scoped incident workflow; broadcasts approved items to Telegram immediately."""
    import uuid
    from contextlib import closing
    from datetime import UTC

    from starlette.concurrency import run_in_threadpool

    from mbi.adapters.state import incident_workflow as workflow
    from mbi.adapters.state.local_backup import backup_database, restore_database

    db = _resolve_profile_database(request.path_params["profile_id"])
    if db is None:
        return JSONResponse({"error": "Database not found for profile"}, status_code=404)
    try:
        payload = await request.json() if request.method == "POST" else {}
        if not isinstance(payload, dict):
            raise ValueError("JSON body must be an object")
        path = request.url.path
        if path.endswith("/review"):
            from mbi.adapters.state.incident_management import dismiss_legacy_observations

            # Auto-dismiss any unapproved review item older than 72 hours
            await run_in_threadpool(
                dismiss_legacy_observations,
                db,
                older_than_hours=72,
                reason="Auto-dismissed after 72h without approval",
            )
            hours_param = request.query_params.get("hours")
            parsed_hours = int(hours_param) if hours_param and hours_param.isdigit() else 72
            hours_val = max(1, min(72, parsed_hours))
            result = await run_in_threadpool(
                workflow.list_review_queue,
                db,
                limit=int(request.query_params.get("limit", 25)),
                after=int(request.query_params.get("cursor", 0)),
                reason=request.query_params.get("reason"),
                order=request.query_params.get("order", "desc"),
                tier=request.query_params.get("tier"),
                hours=hours_val,
            )
        elif "/review/" in path:
            mid_val = int(request.path_params["message_id"])
            action_val = payload.get("action")
            result = await run_in_threadpool(
                workflow.review_observation,
                db,
                mid_val,
                action=action_val,
                reason=payload.get("reason"),
                version=payload.get("version"),
                incident_id=payload.get("incident_id"),
            )
            pid = request.path_params.get("profile_id", "mti")
            manager = getattr(request.app.state, "realtime_manager", None)
            if manager is not None:
                manager.remove_candidate_from_radar(pid, mid_val)
                manager.refresh_uncertain_radar(pid)
            if (
                action_val in {"create", "link"}
                and result.get("incident_id")
                and payload.get("publish_telegram", True)
            ):
                result["telegram_alert"] = await dispatch_review_telegram_alert(
                    pid,
                    db,
                    str(result["incident_id"]),
                    message_id=mid_val,
                    is_new=(action_val == "create"),
                )
        elif path.endswith("/auto-promote"):
            from mbi.adapters.state.incident_management import auto_promote_high_tier_observations
            hours_val = int(payload.get("hours", 72)) if payload else 72
            result = await run_in_threadpool(auto_promote_high_tier_observations, db, hours=hours_val)
            pid = request.path_params.get("profile_id", "mti")
            manager = getattr(request.app.state, "realtime_manager", None)
            if manager is not None:
                manager.refresh_uncertain_radar(pid)
            if payload.get("publish_telegram", True) and result.get("promoted"):
                tg_details: list[dict[str, Any]] = []
                for item in result["promoted"]:
                    tg_res = await dispatch_review_telegram_alert(
                        pid,
                        db,
                        str(item["incident_id"]),
                        message_id=int(item["message_id"]),
                        is_new=True,
                        skip_if_already_sent=(item.get("action") == "confirmed"),
                    )
                    tg_details.append({"message_id": item["message_id"], **tg_res})
                result["telegram_alerts"] = {
                    "sent_count": sum(1 for d in tg_details if d.get("sent")),
                    "skipped_count": sum(1 for d in tg_details if d.get("skipped")),
                    "failed_count": sum(1 for d in tg_details if not d.get("sent") and not d.get("skipped")),
                    "details": tg_details,
                }
        elif path.endswith("/dismiss-legacy"):
            from mbi.adapters.state.incident_management import dismiss_legacy_observations
            older_hours = int(payload.get("older_than_hours", 72)) if payload else 72
            dismiss_reason = str(payload.get("reason", "Archived backlog > 72h")) if payload else "Archived backlog > 72h"
            result = await run_in_threadpool(dismiss_legacy_observations, db, older_than_hours=older_hours, reason=dismiss_reason)
            pid = request.path_params.get("profile_id", "mti")
            manager = getattr(request.app.state, "realtime_manager", None)
            if manager is not None:
                manager.refresh_uncertain_radar(pid)
        elif path.endswith("/promote"):
            from mbi.adapters.state.incident_management import promote_observation
            if "message_id" not in payload:
                return JSONResponse({"error": "message_id is required"}, status_code=400)
            mid = int(payload["message_id"])
            inc_id = payload.get("incident_id")
            result = await run_in_threadpool(promote_observation, db, mid, custom_incident_id=inc_id)
            pid = request.path_params.get("profile_id", "mti")
            manager = getattr(request.app.state, "realtime_manager", None)
            if manager is not None:
                manager.remove_candidate_from_radar(pid, mid)
                manager.refresh_uncertain_radar(pid)
            if result.get("incident_id") and payload.get("publish_telegram", True):
                result["telegram_alert"] = await dispatch_review_telegram_alert(
                    pid,
                    db,
                    str(result["incident_id"]),
                    message_id=mid,
                    is_new=True,
                    skip_if_already_sent=(result.get("action") == "confirmed"),
                )
        elif path.endswith("/preview"):
            kind = "merge" if "/merge/" in path else "split"
            result = await run_in_threadpool(workflow.preview_operation, db, kind, payload)
        elif path.endswith("/read"):
            await run_in_threadpool(
                workflow.mark_read, db, request.path_params["incident_id"], payload.get("sequence")
            )
            result = {"status": "read"}
        elif path.endswith("/undo"):
            result = await run_in_threadpool(
                workflow.undo_operation, db, request.path_params["operation_id"]
            )
        elif path.endswith("/backup"):
            from mbi_api.job_store import get_job_store

            backup = (
                db.parent
                / "backups"
                / (
                    datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
                    + "-"
                    + uuid.uuid4().hex[:8]
                    + ".sqlite"
                )
            )
            result = await run_in_threadpool(
                backup_database, db, backup, profile_id=request.path_params["profile_id"]
            )
            # Verify restoration to a new temporary path, never over the live profile.
            import tempfile

            with tempfile.TemporaryDirectory(dir=backup.parent) as temporary:
                await run_in_threadpool(restore_database, backup, Path(temporary) / "verify.sqlite")
            result = {**result, "path": str(backup), "restore_verified": True}
            jobs_db = get_job_store().db_path
            jobs_backup = jobs_db.parent / "backups" / ("jobs-" + backup.name)
            jobs_result = await run_in_threadpool(
                backup_database, jobs_db, jobs_backup, profile_id="admin-jobs"
            )
            with tempfile.TemporaryDirectory(dir=jobs_backup.parent) as temporary:
                await run_in_threadpool(
                    restore_database, jobs_backup, Path(temporary) / "verify.sqlite"
                )
            result["jobs"] = {**jobs_result, "path": str(jobs_backup), "restore_verified": True}
        else:
            with closing(workflow._open(db, readonly=True)) as connection:
                rows = connection.execute(
                    "SELECT operation_id,kind,reason,actor,created_at,undone_at FROM incident_operations ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
            result = {
                "operations": [
                    dict(
                        zip(
                            ("operation_id", "kind", "reason", "actor", "created_at", "undone_at"),
                            row,
                        )
                    )
                    for row in rows
                ]
            }
        return JSONResponse(result)
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        return JSONResponse(
            {"error": str(error)}, status_code=409 if "changed" in str(error) else 400
        )
    except sqlite3.Error:
        return JSONResponse(
            {"error": "Workflow state unavailable; verify backup/schema and reload."},
            status_code=409,
        )
