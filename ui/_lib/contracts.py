"""Safe value objects shared by the admin UI."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class UiOperation(str, Enum):
    """Operations with summaries approved for the Task 1 UI."""

    STATUS = "status"
    VALIDATE = "validate"
    PROBE_DELIVERY = "probe-delivery"
    RUN = "run"
    REALTIME = "realtime"
    BOOTSTRAP = "bootstrap"
    INCIDENT_STATUS = "incident-status"
    INCIDENT_SHOW = "incident-show"
    INCIDENT_EXPLAIN = "incident-explain"
    ANALYZE_RECENT = "analyze-recent"
    EXPORT_UNREAD = "export-unread"
    READINESS = "readiness"
    QUALITY = "quality"
    JOB_PROGRESS = "job-progress"
    RESET_CHECKPOINT = "reset-checkpoint"
    SYNC = "sync"


@dataclass(frozen=True, slots=True)
class UiResult:
    """Allowlisted command outcome that may be rendered by Streamlit."""

    operation: UiOperation
    succeeded: bool
