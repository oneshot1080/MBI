"""Contract tests: production adapters must satisfy the application ports."""

from __future__ import annotations

import inspect

from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
from mbi.application.publishing.ports import AlertTrackerProtocol


def _keyword_params(func: object) -> set[str]:
    signature = inspect.signature(func)  # type: ignore[arg-type]
    return {
        name
        for name, parameter in signature.parameters.items()
        if parameter.kind is inspect.Parameter.KEYWORD_ONLY
    }


def test_alert_tracker_adapter_accepts_every_protocol_keyword() -> None:
    """A stale port hides the fact that callers rely on adapter-only keywords."""
    protocol = _keyword_params(AlertTrackerProtocol.record_alert)
    adapter = _keyword_params(SQLiteAlertTracker.record_alert)

    assert protocol, "the protocol must document the keywords callers pass"
    assert protocol <= adapter, f"adapter is missing protocol keywords: {protocol - adapter}"


def test_telegram_notifier_factory_accepts_both_config_shapes() -> None:
    """The factory serves provider configs and notifier configs; the port must allow both."""
    from pathlib import Path

    from mbi.adapters.publishing.telegram import TelegramNotifierConfig, create_telegram_notifier
    from mbi.configuration.models import TelegramProviderConfig

    provider = TelegramProviderConfig(
        api_id=1,
        api_hash="hash",
        session=Path("session"),
        source_channel="channel",
        bot_token="token",
        destination_chat=42,
    )
    notifier = TelegramNotifierConfig(bot_token="token", destination_chat="-100")

    class _Http:
        """The factory only stores the session it is given."""

    for config in (provider, notifier):
        adapter = create_telegram_notifier(config, http=_Http())
        assert adapter is not None
