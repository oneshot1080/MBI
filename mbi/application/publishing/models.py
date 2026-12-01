"""Domain models for publishing use cases: Morning Digest, Evening Digest, Realtime Alert."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True, slots=True)
class DigestIncidentItem:
    incident_id: str
    title: str
    category: str  # "vulnerability" or "campaign"
    priority: str  # "critical", "high", "medium", "low"
    priority_weight: int  # critical=4, high=3, medium=2, low=1
    source_count: int
    cves: tuple[str, ...] = ()
    affected_products: tuple[str, ...] = ()
    actors: tuple[str, ...] = ()
    malware: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()
    summary: str = ""
    recommendations: tuple[str, ...] = ()
    source_links: tuple[str, ...] = ()
    matched_rules: tuple[str, ...] = ()
    first_seen_at: str = ""
    last_seen_at: str = ""


@dataclass(frozen=True, slots=True)
class MorningDigestReport:
    start_time: str
    end_time: str
    vulnerabilities: tuple[DigestIncidentItem, ...]
    campaigns: tuple[DigestIncidentItem, ...]
    total_incidents: int
    total_sources: int
    generated_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass(frozen=True, slots=True)
class EveningDigestReport:
    start_time: str
    end_time: str
    vulnerabilities: tuple[DigestIncidentItem, ...]
    campaigns: tuple[DigestIncidentItem, ...]
    total_incidents: int
    total_sources: int
    generated_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass(frozen=True, slots=True)
class RealtimeIncidentAlert:
    incident_id: str
    is_new: bool
    category: str
    vuln_cve: str = "Chưa rõ"
    vuln_type: str = "Chưa rõ"
    cvss: str = "Chưa rõ"
    malware: str = "Chưa rõ"
    threat_actor: str = "Chưa rõ"
    targets: str = "Chưa rõ"
    summary: str = ""
    source_link: str | None = None
    observed_at: str = ""


__all__ = [
    "DigestIncidentItem",
    "EveningDigestReport",
    "MorningDigestReport",
    "RealtimeIncidentAlert",
]
