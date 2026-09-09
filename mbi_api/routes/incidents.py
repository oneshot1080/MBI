"""Incident feed and exploration routes for MBI API."""

from __future__ import annotations

import base64
import json
import os
import tomllib
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi.configuration.discovery import load_profile
from mbi.errors import ConfigError
from ui._lib.config_bundle import resolve_state_dir
from ui._lib.incident_feed import load_incident_cards, severity_rank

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
    try:
        providers = tomllib.loads(
            (_PROFILES_DIR / profile_id / "providers.toml").read_text(encoding="utf-8")
        )
        raw = providers["providers"]["telegram"]["source_channel"].strip()
    except (KeyError, OSError, tomllib.TOMLDecodeError, AttributeError):
        return None
    if raw.startswith("${") and raw.endswith("}"):
        return os.environ.get(raw[2:-1])
    return raw or None


def _resolve_profile_database(profile_id: str) -> Path | None:
    """Resolve the database path for a given profile from runtime.toml or state dir."""
    runtime_toml = _PROFILES_DIR / profile_id / "runtime.toml"
    if runtime_toml.is_file():
        try:
            parsed = tomllib.loads(runtime_toml.read_text(encoding="utf-8"))
            db_val = parsed.get("runtime", {}).get("database")
            if db_val:
                db_path = Path(db_val)
                if db_path.is_file():
                    return db_path
        except Exception:
            pass

    # Fallback to local and system state directories
    state_dir = resolve_state_dir("", os.environ)
    candidates = [
        state_dir / profile_id / f"{profile_id}-state.sqlite",
        state_dir / f"{profile_id}-state.sqlite",
        state_dir / "mti-state.sqlite",
        Path(f"/var/lib/{profile_id}/{profile_id}-state.sqlite"),
        Path(f"/var/lib/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mbi/{profile_id}/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mbi/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mti-digest/{profile_id}/mti-state.sqlite"),
        Path("/var/lib/mti-digest/mti-state.sqlite"),
    ]

    for c in candidates:
        if c.is_file():
            return c

    return None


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
        from_time = _timestamp(request.query_params["from"]) if "from" in request.query_params else None
        to_time = _timestamp(request.query_params["to"]) if "to" in request.query_params else None
        if from_time and to_time and from_time > to_time:
            raise ValueError("from must not be after to")
        after = _decode_cursor(cursor) if cursor else None
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)

    db_path = _resolve_profile_database(profile_id)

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
        seen_at = _timestamp(card_dict["last_seen_at"])
        if from_time and seen_at < from_time:
            continue
        if to_time and seen_at > to_time:
            continue
        # Filter by severity
        if severity_filter:
            target_sev = "unknown" if severity_filter in {"unknown", "chưa xác định"} else severity_filter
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
                    " ".join(rule.get("description", "") for rule in card_dict.get("matched_rules", ())),
                    card_dict.get("threat_actor") or "",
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
        filtered_cards.sort(key=lambda card: (card["last_seen_at"], card["incident_id"]), reverse=True)
    else:
        filtered_cards.sort(key=lambda card: (severity_rank(card["severity"]), card["last_seen_at"], card["incident_id"]), reverse=False)
        filtered_cards.sort(key=lambda card: card["last_seen_at"], reverse=True)
        filtered_cards.sort(key=lambda card: severity_rank(card["severity"]))
    if after:
        try:
            start = next(index + 1 for index, card in enumerate(filtered_cards) if _cursor_key(card, sort) == after)
        except StopIteration:
            return JSONResponse({"error": "incident cursor is no longer available"}, status_code=400)
    else:
        start = 0
    page = filtered_cards[start:start + _PAGE_SIZE]
    return JSONResponse({
        "profile_id": profile_id,
        "incidents": page,
        "total": len(filtered_cards),
        "next_cursor": _encode_cursor(page[-1], sort) if start + _PAGE_SIZE < len(filtered_cards) else None,
    })
