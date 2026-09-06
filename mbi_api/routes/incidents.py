"""Incident feed and exploration routes for MBI API."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mti_digest.configuration.profiles import get_profile
from ui._lib.incident_feed import load_incident_cards


async def list_incidents(request: Request) -> JSONResponse:
    """Query incidents for a profile with search and severity filters."""
    profile_id = request.query_params.get("profile_id", "mti")
    limit_str = request.query_params.get("limit", "50")
    search_query = request.query_params.get("search", "").strip().lower()
    severity_filter = request.query_params.get("severity", "").strip().lower()

    try:
        limit = min(int(limit_str), 200)
    except ValueError:
        limit = 50

    profile = get_profile(profile_id)
    source_channel = profile.source_channel if profile else None

    # Load incident cards
    cards = load_incident_cards(
        source_channel=source_channel,
        limit=limit,
        profile_id=profile_id,
    )

    filtered_cards = []
    for c in cards:
        card_dict = asdict(c)
        # Filter by severity
        if severity_filter and card_dict.get("severity", "").lower() != severity_filter:
            continue

        # Filter by search term
        if search_query:
            searchable_text = " ".join(
                [
                    card_dict.get("incident_id", ""),
                    card_dict.get("event_type", ""),
                    card_dict.get("threat_actor") or "",
                    card_dict.get("summary", ""),
                    " ".join(card_dict.get("targets", ())),
                    " ".join(card_dict.get("cves", ())),
                    " ".join(card_dict.get("affected_products", ())),
                ]
            ).lower()
            if search_query not in searchable_text:
                continue

        filtered_cards.append(card_dict)

    return JSONResponse(
        {
            "profile_id": profile_id,
            "count": len(filtered_cards),
            "incidents": filtered_cards,
        }
    )
