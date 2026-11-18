"""Redact known secret values before text or mappings leave the system boundary."""

from __future__ import annotations

from collections.abc import Iterable, Mapping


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


__all__ = ["redact_mapping", "redact_text"]
