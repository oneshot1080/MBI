"""The single Streamlit boundary for sanitized command results."""

from __future__ import annotations

import streamlit as st

from ui._lib.contracts import UiOperation, UiResult

_SUMMARIES: dict[UiOperation, tuple[str, str]] = {
    UiOperation.STATUS: ("Status check completed.", "Status check could not be completed."),
    UiOperation.VALIDATE: (
        "Configuration validation completed.",
        "Configuration validation failed.",
    ),
    UiOperation.PROBE_DELIVERY: ("Delivery probe completed.", "Delivery probe failed."),
    UiOperation.RUN: ("Batch run completed.", "Batch run failed."),
    UiOperation.REALTIME: ("Realtime operation completed.", "Realtime operation failed."),
    UiOperation.BOOTSTRAP: ("Bootstrap completed.", "Bootstrap failed."),
    UiOperation.INCIDENT_STATUS: (
        "Incident status loaded.",
        "Incident status could not be loaded.",
    ),
    UiOperation.INCIDENT_SHOW: (
        "Incident detail loaded.",
        "Incident detail could not be loaded.",
    ),
    UiOperation.INCIDENT_EXPLAIN: (
        "Observation explanation loaded.",
        "Observation explanation could not be loaded.",
    ),
    UiOperation.ANALYZE_RECENT: (
        "Recent analysis completed.",
        "Recent analysis failed.",
    ),
    UiOperation.EXPORT_UNREAD: (
        "Unread export completed.",
        "Unread export failed.",
    ),
    UiOperation.READINESS: (
        "Readiness checks completed.",
        "Readiness checks failed.",
    ),
    UiOperation.QUALITY: (
        "Quality gate completed.",
        "Quality gate failed.",
    ),
    UiOperation.RESET_CHECKPOINT: (
        "Checkpoint reset completed.",
        "Checkpoint reset failed.",
    ),
}


def render_result(result: UiResult) -> None:
    """Render only the fixed summary approved for an allowlisted operation."""
    succeeded, failed = _SUMMARIES[result.operation]
    if result.succeeded:
        st.success(succeeded)
    else:
        st.error(failed)
