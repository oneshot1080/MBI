"""Ports and protocols for publishing notifications."""

from __future__ import annotations

from typing import Protocol


class TelegramNotifierProtocol(Protocol):
    """Protocol for sending alerts and reports via Telegram bot."""

    async def send_html(self, text: str, disable_preview: bool = True) -> int:
        """Send an HTML-formatted message to the destination chat."""
        ...

    async def send_document(self, filename: str, content: bytes, caption: str = "") -> int:
        """Send a document (e.g. Markdown file) to the destination chat."""
        ...


__all__ = ["TelegramNotifierProtocol"]
