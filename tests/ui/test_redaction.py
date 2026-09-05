"""Tests for the UI output redaction boundary."""

from __future__ import annotations

import ast
from dataclasses import fields
from pathlib import Path

from ui._lib import output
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


def test_renderer_emits_only_fixed_allowlisted_summary(monkeypatch: object) -> None:
    messages: list[str] = []
    monkeypatch.setattr(output.st, "success", messages.append)  # type: ignore[union-attr]
    monkeypatch.setattr(output.st, "error", messages.append)  # type: ignore[union-attr]

    output.render_result(UiResult(operation=UiOperation.INCIDENT_STATUS, succeeded=False))

    assert messages == ["Incident status could not be loaded."]
    assert all("raw-message-text" not in message for message in messages)


def test_every_allowlisted_operation_has_a_fixed_failure_summary(monkeypatch: object) -> None:
    messages: list[str] = []
    monkeypatch.setattr(output.st, "error", messages.append)  # type: ignore[union-attr]

    for operation in UiOperation:
        output.render_result(UiResult(operation=operation, succeeded=False))

    assert messages == [
        "Status check could not be completed.",
        "Configuration validation failed.",
        "Delivery probe failed.",
        "Batch run failed.",
        "Realtime operation failed.",
        "Bootstrap failed.",
        "Incident status could not be loaded.",
        "Incident detail could not be loaded.",
        "Observation explanation could not be loaded.",
        "Recent analysis failed.",
        "Unread export failed.",
        "Readiness checks failed.",
        "Quality gate failed.",
        "Checkpoint reset failed.",
    ]


def test_ui_sources_exclude_raw_and_dynamic_streamlit_values() -> None:
    ui_root = Path(__file__).resolve().parents[2] / "ui"
    sources = [ui_root / "streamlit_app.py", *(ui_root / "app_pages").glob("*.py")]
    display_methods = {"caption", "error", "header", "info", "subheader", "success", "warning"}
    for source in sources:
        contents = source.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(contents)):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if not isinstance(node.func.value, ast.Name) or node.func.value.id != "st":
                continue
            if node.func.attr not in display_methods:
                continue
            assert node.args
            assert isinstance(node.args[0], ast.Constant)
            assert isinstance(node.args[0].value, str)
        assert "render_result(result.stdout" not in contents
        assert "render_result(result.stderr" not in contents
        assert "st.code(" not in contents
        assert "st.metric(" not in contents
        assert "st.table(" not in contents
        assert "st.number_input(" not in contents
        assert "data=content" not in contents
        assert "format_command" not in contents
        assert "st.session_state" not in contents
        assert "read_text_file" not in contents
        assert "read_markdown_text" not in contents
        assert "list_markdown_files" not in contents
        if source.name == "config_bundle.py":
            assert "st.markdown(" not in contents
            assert "st.selectbox(" in contents
            assert "st.text_area(" in contents
            assert "is_safe_config_text" in contents
        elif source.name == "docs.py":
            assert "st.markdown(" in contents
            assert "st.selectbox(" in contents
            assert "st.text_input(" in contents
            assert "search_docs" in contents
        elif source.name == "rules.py":
            assert "st.markdown(" not in contents
            assert "st.selectbox(" in contents
            assert "st.text_area(" in contents
            assert "st.text_input(" in contents
            assert "is_safe_config_text" in contents
        elif source.name == "prompts.py":
            assert "st.markdown(" not in contents
            assert "st.selectbox(" in contents
            assert "st.text_area(" in contents
            assert "is_safe_config_text" in contents
        elif source.name == "profiles.py":
            assert "st.markdown(" not in contents
            assert "st.selectbox(" in contents
            assert "st.text_area(" in contents
            assert "st.text_input(" in contents
            assert "is_safe_config_text" in contents
        elif source.name == "generate_report.py":
            assert "st.markdown(" not in contents
            assert "st.selectbox(" in contents
            assert "st.text_area(" in contents
            assert "st.text_input(" in contents
        else:
            assert "st.markdown(" not in contents
            assert "st.selectbox(" not in contents
            assert "st.text_area(" not in contents
            assert "st.text_input(" not in contents


def test_maintenance_never_executes_or_renders_child_process_output() -> None:
    source = Path(__file__).resolve().parents[2] / "ui" / "app_pages" / "maintenance.py"
    contents = source.read_text(encoding="utf-8")
    assert "subprocess.run" not in contents
    assert "--env-file" not in contents
    assert "capture_output" not in contents
