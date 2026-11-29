"""Ports and protocols for publishing notifications."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class CveEnrichment:
    """Authoritative vulnerability metadata resolved from external threat-intel feeds."""

    cve_id: str
    cvss_score: str | None = None
    cvss_version: str | None = None
    cwe_ids: tuple[str, ...] = ()
    vuln_type: str | None = None
    is_kev: bool = False
    epss_score: float | None = None


class ThreatIntelEnricherProtocol(Protocol):
    """Protocol for enriching CVE/GHSA identifiers with CVSS, CWE, KEV, and EPSS."""

    async def enrich_identifiers(self, identifiers: Sequence[str]) -> dict[str, CveEnrichment]:
        """Return enrichment metadata keyed by uppercase CVE/GHSA identifier."""
        ...


class TelegramNotifierProtocol(Protocol):
    """Protocol for sending alerts and reports via Telegram bot."""

    async def send_html(
        self, text: str, disable_preview: bool = True, reply_to_message_id: int | None = None
    ) -> int:
        """Send an HTML-formatted message to the destination chat."""
        ...

    async def send_document(self, filename: str, content: bytes, caption: str = "") -> int:
        """Send a document (e.g. Markdown file) to the destination chat."""
        ...


class AlertTrackerProtocol(Protocol):
    """Protocol for tracking published alert message IDs."""

    def record_alert(
        self,
        incident_id: str,
        telegram_message_id: int,
        alert_type: str = "new",
        *,
        chat_id: str = "",
        reply_to_message_id: int | None = None,
        title: str = "",
        content_html: str = "",
        message_kind: str | None = None,
    ) -> None:
        """Record a published alert: message id, reply target and sent-message history."""
        ...

    def get_initial_alert_message_id(self, incident_id: str) -> int | None:
        """Retrieve the Telegram message ID of the initial alert to reply to."""
        ...


__all__ = [
    "AlertTrackerProtocol",
    "CveEnrichment",
    "TelegramNotifierProtocol",
    "ThreatIntelEnricherProtocol",
]
