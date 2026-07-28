"""Telegram delivery adapter."""

from mti_digest.publisher import TelegramPublisher


class TelegramReportPublisher(TelegramPublisher):
    """Named adapter boundary for two-part Telegram report delivery."""
