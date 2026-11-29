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
