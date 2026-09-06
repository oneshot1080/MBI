from __future__ import annotations

from pathlib import Path

from scripts import validate_quality


def test_development_quality_workflow_runs_full_repository_checks() -> None:
    assert validate_quality.QUALITY_COMMANDS == (
        ("uv", "run", "ruff", "check", "."),
        ("uv", "run", "ruff", "format", "--check", "."),
        ("uv", "run", "mypy", "mbi", "scripts", "ui", "mbi_api"),
        ("uv", "run", "pytest", "-q"),
    )


def test_development_quality_workflow_has_no_compatibility_baseline() -> None:
    source = validate_quality.__file__
    assert source is not None
    contents = Path(source).read_text(encoding="utf-8")
    assert "BASELINE" not in contents
    assert "--isolated" not in contents
    assert "shell=True" not in contents
