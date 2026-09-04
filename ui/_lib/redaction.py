"""Redact known values before command output reaches the UI."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from ui._lib.contracts import UiResult


def redact_text(text: str, secrets: Mapping[str, str], forbidden: Iterable[str] = ()) -> str:
    """Replace known secret and forbidden values with a fixed marker."""
    result = text
    for value in (*secrets.values(), *forbidden):
        if value:
            result = result.replace(value, "[redacted]")
    return result


def redact_mapping(values: Mapping[str, object], secrets: Mapping[str, str]) -> dict[str, str]:
    """Convert a mapping to display-safe strings."""
    return {key: redact_text(str(value), secrets) for key, value in values.items()}


def redact_result(exit_code: int, stdout: str, stderr: str, secrets: Mapping[str, str]) -> UiResult:
    """Create the only command result type that may reach Streamlit."""
    return UiResult(
        exit_code=exit_code,
        stdout=redact_text(stdout, secrets),
        stderr=redact_text(stderr, secrets),
    )
