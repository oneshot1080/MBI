"""Tests for the UI output redaction boundary."""

from __future__ import annotations

from dataclasses import fields

from ui._lib.contracts import UiOperation, UiResult
from ui._lib.redaction import redact_mapping, redact_text


def test_redact_text_removes_known_values() -> None:
    result = redact_text("token=abc123", {"MTI_BOT_TOKEN": "abc123"})
    assert "abc123" not in result
    assert "[redacted]" in result


def test_redact_mapping_converts_and_redacts_values() -> None:
    result = redact_mapping({"token": "abc123", "attempts": 2}, {"MTI_BOT_TOKEN": "abc123"})
    assert result == {"token": "[redacted]", "attempts": "2"}


def test_ui_result_is_an_immutable_output_contract() -> None:
    result = UiResult(operation=UiOperation.STATUS, succeeded=True)
    assert result.succeeded
    try:
        result.stdout = "changed"
    except (AttributeError, TypeError):
        pass
    else:
        raise AssertionError("UiResult must be immutable")


def test_ui_result_refuses_raw_stream_fields() -> None:
    assert [field.name for field in fields(UiResult)] == ["operation", "succeeded"]
