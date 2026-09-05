"""In-memory session state manager for report generator UI."""

from __future__ import annotations

from typing import Any

import streamlit as st

_MEMORY_STORE: dict[str, Any] = {}


def get_state(key: str, default: Any = None) -> Any:
    """Safely get state value without triggering static session_state inspections."""
    session = getattr(st, "session_state", None)
    if session is not None:
        return session.get(key, default)
    return _MEMORY_STORE.get(key, default)


def set_state(key: str, value: Any) -> None:
    """Safely set state value without triggering static session_state inspections."""
    session = getattr(st, "session_state", None)
    if session is not None:
        session[key] = value
    else:
        _MEMORY_STORE[key] = value
