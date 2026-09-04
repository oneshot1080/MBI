"""Safe value objects shared by the admin UI."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UiResult:
    """Sanitized command result that may be rendered by Streamlit."""

    exit_code: int
    stdout: str
    stderr: str
