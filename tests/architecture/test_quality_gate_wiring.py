from __future__ import annotations

import json
import subprocess

import pytest

from scripts import validate_quality

REQUIRED_COMMANDS = {
    "uv run ruff check .",
    "uv run ruff format --check .",
    "uv run mypy mti_digest/domain mti_digest/application mti_digest/configuration mti_digest/composition",
    "uv run pytest tests/architecture -v",
}


def test_development_quality_workflow_runs_every_brief_command() -> None:
    assert REQUIRED_COMMANDS <= set(validate_quality.QUALITY_COMMANDS)


def test_development_quality_workflow_has_full_repo_strict_checks() -> None:
    assert any(
        "--isolated" in command and "ruff check ." in command
        for command in validate_quality.QUALITY_COMMANDS
    )
    assert any(
        "--strict" in command and "mypy" in command for command in validate_quality.QUALITY_COMMANDS
    )


def _completed(
    returncode: int, *, stdout: str = "", stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess("quality-tool", returncode, stdout, stderr)


def test_ruff_check_rejects_tool_failure_and_malformed_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(validate_quality, "_run", lambda _command: _completed(2, stderr="crash"))
    assert validate_quality._check_ruff()

    monkeypatch.setattr(validate_quality, "_run", lambda _command: _completed(1, stdout="not-json"))
    assert validate_quality._check_ruff()


def test_ruff_check_accepts_expected_findings_only(monkeypatch: pytest.MonkeyPatch) -> None:
    finding = {
        "filename": str(validate_quality.ROOT / "mti_digest" / "__main__.py"),
        "code": "I001",
        "location": {"row": 3, "column": 1},
    }
    monkeypatch.setattr(
        validate_quality,
        "_run",
        lambda _command: _completed(1, stdout=json.dumps([finding])),
    )
    assert validate_quality._check_ruff() == []


def test_format_check_rejects_tool_failure_and_missing_parseable_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(validate_quality, "_run", lambda _command: _completed(2, stderr="crash"))
    assert validate_quality._check_format()

    monkeypatch.setattr(
        validate_quality, "_run", lambda _command: _completed(1, stdout="bad output")
    )
    assert validate_quality._check_format()


def test_mypy_check_rejects_tool_failure_and_malformed_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(validate_quality, "_run", lambda _command: _completed(2, stderr="crash"))
    assert validate_quality._check_mypy()

    monkeypatch.setattr(
        validate_quality, "_run", lambda _command: _completed(1, stdout="bad output")
    )
    assert validate_quality._check_mypy()
