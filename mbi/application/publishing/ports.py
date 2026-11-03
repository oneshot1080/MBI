"""Ports and protocols for publishing notifications."""

from __future__ import annotations

from typing import Protocol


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
        self, incident_id: str, telegram_message_id: int, alert_type: str = "new"
    ) -> None:
        """Record the Telegram message ID of a published alert."""
        ...

    def get_initial_alert_message_id(self, incident_id: str) -> int | None:
        """Retrieve the Telegram message ID of the initial alert to reply to."""
        ...


__all__ = [
    "TelegramNotifierProtocol",
    "AlertTrackerProtocol",
]
