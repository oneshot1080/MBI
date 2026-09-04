"""Tests for the UI output redaction boundary."""

from __future__ import annotations

from pathlib import Path

from ui._lib.contracts import UiResult
from ui._lib.redaction import redact_mapping, redact_text


def test_redact_text_removes_known_values() -> None:
    result = redact_text("token=abc123", {"MTI_BOT_TOKEN": "abc123"})
    assert "abc123" not in result
    assert "[redacted]" in result


def test_redact_mapping_converts_and_redacts_values() -> None:
    result = redact_mapping({"token": "abc123", "attempts": 2}, {"MTI_BOT_TOKEN": "abc123"})
    assert result == {"token": "[redacted]", "attempts": "2"}


def test_ui_result_is_an_immutable_output_contract() -> None:
    result = UiResult(exit_code=1, stdout="safe output", stderr="safe error")
    assert result.exit_code == 1
    try:
        result.stdout = "changed"
    except (AttributeError, TypeError):
        pass
    else:
        raise AssertionError("UiResult must be immutable")


def test_ui_pages_do_not_render_raw_source_content() -> None:
    pages = Path(__file__).resolve().parents[2] / "ui" / "app_pages"
    for source in pages.glob("*.py"):
        contents = source.read_text(encoding="utf-8")
        assert "st.code(" not in contents
        assert "st.markdown(content" not in contents
        assert "data=content" not in contents
