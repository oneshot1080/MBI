"""Run repository quality gates and enforce exact legacy baselines.

This module is development-only. It is not imported by the application or
deployment preflight paths.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parents[1]
QUALITY_COMMANDS = (
    "uv run ruff check .",
    "uv run ruff format --check .",
    "uv run mypy mti_digest/domain mti_digest/application mti_digest/configuration mti_digest/composition",
    "uv run pytest tests/architecture -v",
    "uv run ruff check . --isolated --select E4,E7,E9,F,I,ASYNC,C901 --output-format=json",
    "uv run ruff format --check . --isolated --line-length 100",
    "uv run mypy --strict --follow-imports=normal mti_digest/domain mti_digest/application mti_digest/configuration mti_digest/composition",
)

# Exact pre-existing Ruff findings. The validator rejects any new
# (file, rule, line, column) tuple even when the normal command uses a
# temporary compatibility exception.
RUFF_BASELINE = {
    ("mti_digest/adapters/publishing/telegram.py", "C901", 94, 15),
    ("mti_digest/__main__.py", "I001", 3, 1),
    ("mti_digest/adapters/report/markdown.py", "I001", 3, 1),
    ("mti_digest/adapters/source/telegram.py", "I001", 3, 1),
    ("mti_digest/application/digest_processor.py", "I001", 3, 1),
    ("mti_digest/application/ports.py", "I001", 3, 1),
    ("mti_digest/application/run_coordinator.py", "I001", 3, 1),
    ("mti_digest/application/run_coordinator.py", "F401", 18, 38),
    ("mti_digest/application/run_ports.py", "I001", 3, 1),
    ("mti_digest/bootstrap.py", "I001", 3, 1),
    ("mti_digest/bootstrap.py", "F401", 20, 53),
    ("mti_digest/bootstrap.py", "F401", 24, 54),
    ("mti_digest/cli.py", "I001", 3, 1),
    ("mti_digest/cli.py", "C901", 80, 5),
    ("mti_digest/cli.py", "C901", 82, 5),
    ("mti_digest/codex.py", "I001", 3, 1),
    ("mti_digest/composition/factory.py", "I001", 3, 1),
    ("mti_digest/config.py", "I001", 3, 1),
    ("mti_digest/configuration/loader.py", "I001", 3, 1),
    ("mti_digest/configuration/loader.py", "F401", 21, 48),
    ("mti_digest/configuration/loader.py", "F541", 59, 37),
    ("mti_digest/configuration/loader.py", "C901", 327, 5),
    ("mti_digest/configuration/models.py", "I001", 3, 1),
    ("mti_digest/pipeline.py", "I001", 3, 1),
    ("mti_digest/report.py", "I001", 3, 1),
    ("mti_digest/runtime/contracts.py", "F401", 5, 29),
    ("mti_digest/runtime/dispatch.py", "F401", 5, 29),
    ("mti_digest/validation.py", "I001", 3, 1),
    ("scripts/analyze_recent_mti.py", "E402", 17, 1),
    ("scripts/analyze_recent_mti.py", "I001", 17, 1),
    ("scripts/analyze_recent_mti.py", "E402", 18, 1),
    ("scripts/analyze_recent_mti.py", "E402", 19, 1),
    ("scripts/analyze_recent_mti.py", "E402", 20, 1),
    ("scripts/analyze_recent_mti.py", "E402", 21, 1),
    ("scripts/analyze_recent_mti.py", "E402", 22, 1),
    ("scripts/analyze_recent_mti.py", "E402", 23, 1),
    ("scripts/check_production_readiness.py", "E402", 18, 1),
    ("scripts/check_production_readiness.py", "I001", 18, 1),
    ("scripts/check_production_readiness.py", "E402", 19, 1),
    ("scripts/export_unread_mti.py", "E402", 18, 1),
    ("scripts/export_unread_mti.py", "I001", 18, 1),
    ("scripts/export_unread_mti.py", "E402", 19, 1),
    ("scripts/export_unread_mti.py", "F401", 19, 31),
    ("scripts/export_unread_mti.py", "E402", 20, 1),
    ("scripts/rebase_recent_mti.py", "E402", 15, 1),
    ("scripts/rebase_recent_mti.py", "E402", 16, 1),
    ("scripts/rebase_recent_mti.py", "E402", 17, 1),
    ("scripts/rebase_recent_mti.py", "E402", 18, 1),
    ("scripts/rebase_recent_mti.py", "E402", 19, 1),
    ("scripts/setup_telegram_session.py", "I001", 8, 1),
    ("tests/architecture/test_dependency_rules.py", "I001", 1, 1),
    ("tests/architecture/test_no_legacy_production_path.py", "I001", 1, 1),
    ("tests/composition/test_factory.py", "I001", 1, 1),
    ("tests/configuration/test_loader.py", "I001", 1, 1),
    ("tests/contracts/test_filesystem_state_adapter.py", "I001", 1, 1),
    ("tests/deployment/test_systemd_compiler.py", "I001", 1, 1),
    ("tests/runtime/test_dispatch.py", "I001", 1, 1),
    ("tests/runtime/test_realtime.py", "I001", 1, 1),
    ("tests/test_acceptance.py", "I001", 3, 1),
    ("tests/test_architecture_baseline.py", "I001", 1, 1),
    ("tests/test_cli.py", "I001", 1, 1),
    ("tests/test_codex.py", "I001", 1, 1),
    ("tests/test_export_unread.py", "I001", 1, 1),
    ("tests/test_operations.py", "I001", 7, 1),
    ("tests/test_pipeline.py", "I001", 1, 1),
    ("tests/test_publisher.py", "I001", 1, 1),
    ("tests/test_repository_scope.py", "I001", 1, 1),
    ("tests/test_state.py", "I001", 1, 1),
}

FORMAT_BASELINE = {
    "mti_digest/chunking.py",
    "mti_digest/adapters/source/telegram.py",
    "mti_digest/application/digest_processor.py",
    "mti_digest/application/ports.py",
    "mti_digest/application/process_messages.py",
    "mti_digest/application/run_coordinator.py",
    "mti_digest/bootstrap.py",
    "mti_digest/cli.py",
    "mti_digest/codex.py",
    "mti_digest/composition/factory.py",
    "mti_digest/composition/registry.py",
    "mti_digest/config.py",
    "mti_digest/configuration/loader.py",
    "mti_digest/deployment/systemd_compiler.py",
    "mti_digest/pipeline.py",
    "mti_digest/publisher.py",
    "mti_digest/report.py",
    "mti_digest/runtime/state_machine.py",
    "mti_digest/state.py",
    "mti_digest/validation.py",
    "scripts/analyze_recent_mti.py",
    "scripts/check_production_readiness.py",
    "scripts/export_unread_mti.py",
    "scripts/rebase_recent_mti.py",
    "scripts/setup_telegram_session.py",
    "tests/application/test_process_messages.py",
    "tests/application/test_run_coordinator.py",
    "tests/architecture/test_dependency_rules.py",
    "tests/architecture/test_no_legacy_production_path.py",
    "tests/architecture/test_public_contract_types.py",
    "tests/composition/test_bootstrap.py",
    "tests/composition/test_factory.py",
    "tests/configuration/test_loader.py",
    "tests/configuration/test_models.py",
    "tests/contracts/test_telegram_source_adapter.py",
    "tests/deployment/test_systemd_compiler.py",
    "tests/runtime/test_dispatch.py",
    "tests/runtime/test_realtime.py",
    "tests/test_acceptance.py",
    "tests/test_analyze_recent_mti.py",
    "tests/test_chunking.py",
    "tests/test_cli.py",
    "tests/test_codex.py",
    "tests/test_config.py",
    "tests/test_export_unread.py",
    "tests/test_operations.py",
    "tests/test_pipeline.py",
    "tests/test_production_readiness.py",
    "tests/test_publisher.py",
    "tests/test_report.py",
    "tests/test_repository_scope.py",
    "tests/test_source.py",
    "tests/test_state.py",
    "tests/test_validation.py",
}

MYPY_BASELINE: set[tuple[str, int, str]] = {
    ("mti_digest/adapters/report/filesystem.py", 10, "no-untyped-def"),
    ("mti_digest/adapters/report/filesystem.py", 14, "no-any-return"),
    ("mti_digest/adapters/report/markdown.py", 9, "no-untyped-def"),
    ("mti_digest/adapters/source/telegram.py", 31, "no-any-return"),
    ("mti_digest/application/digest_processor.py", 82, "no-untyped-def"),
    ("mti_digest/codex.py", 72, "no-any-return"),
    ("mti_digest/codex.py", 113, "no-any-return"),
    ("mti_digest/codex.py", 232, "no-any-return"),
    ("mti_digest/codex.py", 275, "no-any-return"),
    ("mti_digest/codex.py", 319, "attr-defined"),
    ("mti_digest/codex.py", 333, "attr-defined"),
    ("mti_digest/composition/factory.py", 45, "operator"),
    ("mti_digest/composition/factory.py", 48, "attr-defined"),
    ("mti_digest/composition/factory.py", 49, "arg-type"),
    ("mti_digest/composition/factory.py", 58, "attr-defined"),
    ("mti_digest/composition/factory.py", 59, "arg-type"),
    ("mti_digest/composition/factory.py", 71, "operator"),
    ("mti_digest/configuration/loader.py", 99, "arg-type"),
    ("mti_digest/configuration/loader.py", 114, "arg-type"),
    ("mti_digest/configuration/loader.py", 132, "arg-type"),
    ("mti_digest/configuration/loader.py", 133, "arg-type"),
    ("mti_digest/configuration/loader.py", 149, "arg-type"),
    ("mti_digest/configuration/loader.py", 157, "arg-type"),
    ("mti_digest/configuration/loader.py", 174, "arg-type"),
    ("mti_digest/configuration/loader.py", 196, "arg-type"),
    ("mti_digest/configuration/loader.py", 220, "arg-type"),
    ("mti_digest/pipeline.py", 97, "arg-type"),
    ("mti_digest/pipeline.py", 98, "arg-type"),
    ("mti_digest/pipeline.py", 100, "arg-type"),
    ("mti_digest/pipeline.py", 100, "return-value"),
    ("mti_digest/pipeline.py", 169, "no-any-return"),
}


def _run(command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=ROOT, shell=True, capture_output=True, text=True)


def _relative(path: str) -> str:
    return Path(path).resolve().relative_to(ROOT.resolve()).as_posix()


def _tool_failure(
    label: str, result: subprocess.CompletedProcess[str], expected: set[int]
) -> list[str]:
    if result.returncode not in expected:
        return [f"{label} failed with return code {result.returncode}: {result.stderr.strip()}"]
    return []


def _check_ruff() -> list[str]:
    result = _run(
        "uv run ruff check . --isolated --select E4,E7,E9,F,I,ASYNC,C901 --output-format=json"
    )
    failures = _tool_failure("Ruff", result, {0, 1})
    if failures:
        return failures
    try:
        findings = json.loads(result.stdout or "[]")
        if not isinstance(findings, list):
            raise ValueError("expected a JSON list")
        actual = {
            (
                _relative(item["filename"]),
                item["code"],
                item["location"]["row"],
                item["location"]["column"],
            )
            for item in findings
        }
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        return [f"Ruff returned malformed JSON: {error}"]
    if result.returncode == 0 and actual:
        return ["Ruff returned findings with an unexpected success code"]
    if result.returncode == 1 and not actual:
        return ["Ruff returned failure without parseable findings"]
    return [f"unexpected Ruff finding: {item}" for item in sorted(actual - RUFF_BASELINE)]


def _check_format() -> list[str]:
    result = _run("uv run ruff format --check . --isolated --line-length 100")
    failures = _tool_failure("Ruff format", result, {0, 1})
    if failures:
        return failures
    actual = {
        line.split("Would reformat: ", 1)[1].replace("\\", "/")
        for line in (result.stdout + result.stderr).splitlines()
        if "Would reformat: " in line
    }
    if result.returncode == 0 and actual:
        return ["Ruff format returned findings with an unexpected success code"]
    if result.returncode == 1 and not actual:
        return ["Ruff format returned failure without parseable findings"]
    return [f"unexpected format finding: {item}" for item in sorted(actual - FORMAT_BASELINE)]


def _check_mypy() -> list[str]:
    with tempfile.NamedTemporaryFile("w", suffix=".ini", delete=False, encoding="utf-8") as config:
        config.write(
            "[mypy]\npython_version = 3.12\nstrict = True\n"
            "ignore_missing_imports = True\nexplicit_package_bases = True\n"
            "check_untyped_defs = True\nfollow_imports = normal\n"
        )
        config_path = config.name
    try:
        result = _run(
            f'uv run mypy --config-file "{config_path}" '
            "mti_digest/domain mti_digest/application mti_digest/configuration mti_digest/composition"
        )
    finally:
        Path(config_path).unlink(missing_ok=True)
    failures = _tool_failure("mypy", result, {0, 1})
    if failures:
        return failures
    actual: set[tuple[str, int, str]] = set()
    output_lines = (result.stdout + result.stderr).splitlines()
    malformed_error_lines: list[str] = []
    for line in output_lines:
        match = re.match(r"(.+?):(\d+): error: (.+) \[([^]]+)\]$", line)
        if match:
            actual.add((_relative(match.group(1)), int(match.group(2)), match.group(4)))
        elif " error:" in line:
            malformed_error_lines.append(line)
    if malformed_error_lines:
        return [f"mypy returned malformed diagnostic: {malformed_error_lines[0]}"]
    if result.returncode == 0 and actual:
        return ["mypy returned findings with an unexpected success code"]
    if result.returncode == 1 and not actual:
        return ["mypy returned failure without parseable findings"]
    return [f"unexpected mypy finding: {item}" for item in sorted(actual - MYPY_BASELINE)]


def main() -> int:
    failures: list[str] = []
    for command in QUALITY_COMMANDS[:4]:
        result = _run(command)
        if result.returncode:
            failures.append(f"quality command failed: {command}\n{result.stdout}{result.stderr}")
    failures.extend(_check_ruff())
    failures.extend(_check_format())
    failures.extend(_check_mypy())
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print("development quality gate passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
