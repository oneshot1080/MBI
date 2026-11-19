"""Admin routes for inspecting outbound messages sent to Telegram channels."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi.adapters.state.alert_tracker import (
    get_sent_telegram_message,
    list_sent_telegram_messages,
)
from mbi_api.routes.incidents import _resolve_profile_database

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PROFILES_DIR = _PROJECT_ROOT / "config" / "profiles"


def _destination_chat(profile_id: str) -> str | None:
    """Resolve configured Telegram destination chat ID/handle without exposing bot token."""
    try:
        providers = tomllib.loads(
            (_PROFILES_DIR / profile_id / "providers.toml").read_text(encoding="utf-8")
        )
        raw = str(providers["providers"]["telegram"]["destination_chat"]).strip()
    except (KeyError, OSError, tomllib.TOMLDecodeError, AttributeError):
        return None
    if raw.startswith("${") and raw.endswith("}"):
        return os.environ.get(raw[2:-1]) or None
    return raw or None


async def list_sent_messages(request: Request) -> JSONResponse:
    """List paginated outbound Telegram messages for a profile."""
    profile_id = request.path_params.get("profile_id", "mti").strip()
    db_path = _resolve_profile_database(profile_id)
    dest_chat = _destination_chat(profile_id)

    if db_path is None:
        return JSONResponse({
            "profile_id": profile_id,
            "destination_chat": dest_chat,
            "messages": [],
            "total": 0,
            "limit": 50,
            "offset": 0,
            "stats": {
                "total_all": 0,
                "with_content": 0,
                "metadata_only": 0,
                "by_kind": {},
                "latest_sent_at": None,
            },
        })

    q = request.query_params.get("q", "")
    kind = request.query_params.get("kind", "all")
    incident_id = request.query_params.get("incident_id", "")
    content_filter = request.query_params.get("content_filter", "all")
    try:
        limit = max(1, min(int(request.query_params.get("limit", "50")), 200))
    except ValueError:
        limit = 50
    try:
        offset = max(0, int(request.query_params.get("offset", "0")))
    except ValueError:
        offset = 0

    data = await run_in_threadpool(
        list_sent_telegram_messages,
        db_path,
        query=q,
        kind=kind,
        incident_id=incident_id,
        content_filter=content_filter,
        limit=limit,
        offset=offset,
    )
    data["profile_id"] = profile_id
    data["destination_chat"] = dest_chat
    return JSONResponse(data)


async def get_sent_message_detail(request: Request) -> JSONResponse:
    """Return full HTML content and attachment for one outbound Telegram message."""
    profile_id = request.path_params.get("profile_id", "mti").strip()
    raw_id = request.path_params.get("record_id")
    try:
        record_id = int(raw_id)
    except (TypeError, ValueError):
        return JSONResponse({"error": "Invalid record_id"}, status_code=400)

    db_path = _resolve_profile_database(profile_id)
    if db_path is None:
        return JSONResponse({"error": f"Database not found for profile '{profile_id}'"}, status_code=404)

    record = await run_in_threadpool(get_sent_telegram_message, db_path, record_id)
    if record is None:
        return JSONResponse({"error": f"Sent message #{record_id} not found"}, status_code=404)

    record["profile_id"] = profile_id
    record["destination_chat"] = record.get("chat_id") or _destination_chat(profile_id) or ""
    return JSONResponse(record)


__all__ = ["get_sent_message_detail", "list_sent_messages"]
