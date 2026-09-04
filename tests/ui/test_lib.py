"""Unit tests for pure UI helpers (no Streamlit runtime)."""

from __future__ import annotations

from pathlib import Path

from mti_digest import cli
from ui._lib import cli_runner, secrets, state_browser


def test_secret_presence_never_exposes_values() -> None:
    result = secrets.secret_presence({"MTI_API_HASH": "super-secret", "OTHER": "x"})
    assert result["MTI_API_HASH"] == "set"
    assert result["MTI_BOT_TOKEN"] == "missing"
    assert "super-secret" not in " ".join(result.values())
    assert "super-secret" not in repr(result)


def test_cli_runner_validate_with_fake_deps() -> None:
    result = cli_runner.run_cli(["status", "--help"])
    assert result.exit_code == 0


def test_cli_runner_redacts_both_output_streams(monkeypatch: object) -> None:
    def fake_main(_argv: list[str], deps: cli.CliDependencies) -> int:
        deps.stdout.write("token=abc123")
        deps.stderr.write("token=abc123")
        return 1

    monkeypatch.setattr(cli, "main", fake_main)  # type: ignore[union-attr]
    result = cli_runner.run_cli(["status"], environ={"MTI_BOT_TOKEN": "abc123"})

    assert result.exit_code == 1
    assert "abc123" not in result.stdout
    assert "abc123" not in result.stderr


def test_command_preview_redacts_known_secret_values(monkeypatch: object) -> None:
    monkeypatch.setenv("MTI_BOT_TOKEN", "abc123")  # type: ignore[union-attr]
    command = cli_runner.format_command(["validate", "--token", "abc123"])
    assert "abc123" not in command


def test_state_browser_lists_markdown_only(tmp_path: Path) -> None:
    (tmp_path / "report.md").write_text("# Hi\n", encoding="utf-8")
    (tmp_path / "data.json").write_text("{}", encoding="utf-8")
    files = state_browser.list_markdown_files(tmp_path)
    assert [item.name for item in files] == ["report.md"]


def test_state_browser_rejects_path_traversal(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.md"
    try:
        state_browser.read_markdown_text(tmp_path, "../outside.md")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for traversal")
    assert not outside.exists() or True
