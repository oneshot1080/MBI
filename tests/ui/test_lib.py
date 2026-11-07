"""Unit tests for pure UI helpers (no Streamlit runtime)."""

from __future__ import annotations

from pathlib import Path

from mbi import cli
from ui._lib import cli_runner, config_bundle, secrets, state_browser
from ui._lib.contracts import UiOperation, UiResult


def test_secret_presence_never_exposes_values() -> None:
    result = secrets.secret_presence({"MTI_API_HASH": "super-secret", "OTHER": "x"})
    assert result["MTI_API_HASH"] == "set"
    assert result["MTI_BOT_TOKEN"] == "missing"
    assert "super-secret" not in " ".join(result.values())
    assert "super-secret" not in repr(result)


def test_cli_runner_returns_allowlisted_status_result() -> None:
    result = cli_runner.run_cli(["status", "--help"])
    assert result == UiResult(operation=UiOperation.STATUS, succeeded=True)


def test_cli_runner_keeps_raw_streams_out_of_result(monkeypatch: object) -> None:
    def fake_main(_argv: list[str], deps: cli.CliDependencies) -> int:
        deps.stdout.write("raw-message-text incident-id=incident-123")
        deps.stderr.write("env-file-only-secret")
        return 1

    monkeypatch.setattr(cli, "main", fake_main)  # type: ignore[union-attr]
    result = cli_runner.run_cli(["status"], environ={})

    assert result == UiResult(operation=UiOperation.STATUS, succeeded=False)
    assert not hasattr(result, "stdout")
    assert not hasattr(result, "stderr")


def test_cli_runner_rejects_unknown_operations() -> None:
    try:
        cli_runner.run_cli(["custom-operation"])
    except ValueError:
        pass
    else:
        raise AssertionError("expected an unknown operation to be rejected")


def test_state_browser_lists_markdown_only(tmp_path: Path) -> None:
    (tmp_path / "report.md").write_text("# Hi\n", encoding="utf-8")
    (tmp_path / "data.json").write_text("{}", encoding="utf-8")
    files = state_browser.list_markdown_files(tmp_path)
    assert [item.name for item in files] == ["report.md"]


def test_state_browser_rejects_path_traversal(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.md"
    outside.write_text("outside content", encoding="utf-8")
    try:
        state_browser.read_markdown_text(tmp_path, "../outside.md")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for traversal")
    assert outside.read_text(encoding="utf-8") == "outside content"


def test_config_content_for_display_rejects_resolved_values() -> None:
    environ = {"MTI_BOT_TOKEN": "bot-token-secret"}

    assert config_bundle.is_safe_config_text("[service]\nmode = 'triggered'\n", environ)
    assert not config_bundle.is_safe_config_text("token = 'bot-token-secret'\n", environ)


def test_bundle_file_docs_cover_all_bundle_files() -> None:
    for member in config_bundle.BUNDLE_FILES:
        doc = config_bundle.get_bundle_file_doc(member)
        assert doc is not None, f"Missing documentation for {member}"
        assert "title" in doc and doc["title"]
        assert "summary" in doc and doc["summary"]
        assert "parameters" in doc and len(doc["parameters"]) > 0
        for param, explanation in doc["parameters"]:
            assert param and explanation


def test_parse_toml_doc_extracts_comments_and_parameters() -> None:
    root = Path(__file__).resolve().parents[2]
    service_content = (root / "config" / "service.toml").read_text(encoding="utf-8")
    doc_struct = config_bundle.parse_toml_doc(service_content, "service.toml")
    assert "Lập lịch" in doc_struct.title
    assert "Triggered" in doc_struct.summary
    param_keys = [p.key for p in doc_struct.parameters]
    assert "service.mode" in param_keys
    assert "service.active_days" in param_keys
    assert "service.trigger.every_minutes" in param_keys

    mode_param = next(p for p in doc_struct.parameters if p.key == "service.mode")
    assert "triggered" in mode_param.doc

    days_param = next(p for p in doc_struct.parameters if p.key == "service.active_days")
    assert days_param.value_type == "list"
    assert "monday" in days_param.value


def test_update_toml_parameters_preserves_comments_and_structure() -> None:
    root = Path(__file__).resolve().parents[2]
    service_content = (root / "config" / "service.toml").read_text(encoding="utf-8")
    updated = config_bundle.update_toml_parameters(
        service_content,
        {
            "service.mode": "realtime",
            "service.active_days": ["monday", "tuesday", "saturday"],
            "service.trigger.every_minutes": 30,
        },
    )
    assert "# @title:" in updated
    assert "# @doc:" in updated
    assert 'mode = "realtime"' in updated
    assert "every_minutes = 30" in updated
    assert '["monday", "tuesday", "saturday"]' in updated

    parsed = config_bundle.tomllib.loads(updated)
    assert parsed["service"]["mode"] == "realtime"
    assert parsed["service"]["trigger"]["every_minutes"] == 30
    assert parsed["service"]["active_days"] == ["monday", "tuesday", "saturday"]


def test_toml_doc_exposes_typed_form_schema() -> None:
    root = Path(__file__).resolve().parents[2]
    content = (root / "config" / "service.toml").read_text(encoding="utf-8")
    schema = config_bundle.serialize_toml_doc(
        config_bundle.parse_toml_doc(content, "service.toml")
    )

    mode = next(item for item in schema["parameters"] if item["key"] == "service.mode")
    days = next(item for item in schema["parameters"] if item["key"] == "service.active_days")
    start = next(item for item in schema["parameters"] if item["key"] == "service.trigger.active_start")
    assert mode["control_type"] == "select"
    assert mode["required"] is True
    assert mode["options"] == ["triggered", "realtime"]
    assert days["control_type"] == "string_list"
    assert days["value"] == ["monday", "tuesday", "wednesday", "thursday", "friday"]
    assert start["control_type"] == "time"


def test_parse_and_update_rules_toml_with_array_of_tables() -> None:
    root = Path(__file__).resolve().parents[2]
    rules_content = (root / "config" / "profiles" / "mti" / "rules.toml").read_text(
        encoding="utf-8"
    )
    doc_struct = config_bundle.parse_toml_doc(rules_content, "profiles/mti/rules.toml")

    keys = [p.key for p in doc_struct.parameters]
    assert "rules.priorities.critical" in keys
    assert "rules.catalogs.popular_products" in keys
    assert "rules.entries[0].id" in keys
    assert "rules.entries[1].id" in keys

    # Verify each parameter key is unique
    assert len(keys) == len(set(keys))

    # Test updating both normal section and array-of-tables item
    updated = config_bundle.update_toml_parameters(
        rules_content,
        {
            "rules.priorities.critical": 120,
            "rules.entries[0].priority": "critical",
        },
    )
    assert "critical = 120" in updated
    parsed = config_bundle.tomllib.loads(updated)
    assert parsed["rules"]["priorities"]["critical"] == 120
    assert parsed["rules"]["entries"][0]["priority"] == "critical"
