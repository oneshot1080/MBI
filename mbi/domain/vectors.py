"""Domain models for incident semantic vector indexing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class SemanticMatch:
    """A semantic vector search match for an incident."""

    incident_id: str
    score: float
    matched_text: str = ""


@dataclass(frozen=True, slots=True)
class IncidentVector:
    """Stored vector embedding for an incident."""

    incident_id: str
    text_content: str
    vector: tuple[float, ...]
    updated_at: datetime
