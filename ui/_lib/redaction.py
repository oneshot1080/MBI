"""Redact known values before command output reaches the UI (re-exported from mbi.redaction)."""

from __future__ import annotations

from mbi.redaction import redact_mapping, redact_text

__all__ = ["redact_mapping", "redact_text"]
