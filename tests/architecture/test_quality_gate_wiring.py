from __future__ import annotations

from scripts.validate_quality import QUALITY_COMMANDS

REQUIRED_COMMANDS = {
    "uv run ruff check .",
    "uv run ruff format --check .",
    "uv run mypy mti_digest/domain mti_digest/application mti_digest/configuration mti_digest/composition",
    "uv run pytest tests/architecture -v",
}


def test_development_quality_workflow_runs_every_brief_command() -> None:
    assert REQUIRED_COMMANDS <= set(QUALITY_COMMANDS)


def test_development_quality_workflow_has_full_repo_strict_checks() -> None:
    assert any(
        "--isolated" in command and "ruff check ." in command for command in QUALITY_COMMANDS
    )
    assert any("--strict" in command and "mypy" in command for command in QUALITY_COMMANDS)
