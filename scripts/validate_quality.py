"""Run the complete development quality gate without compatibility baselines."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
QUALITY_COMMANDS = (
    ("uv", "run", "ruff", "check", "."),
    ("uv", "run", "ruff", "format", "--check", "."),
    ("uv", "run", "mypy", "mti_digest", "scripts", "ui", "mbi_api"),
    ("uv", "run", "pytest", "-q"),
)


def _run(command: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True)


def main() -> int:
    failures: list[str] = []
    for command in QUALITY_COMMANDS:
        result = _run(command)
        if result.returncode:
            failures.append(f"{' '.join(command)} failed:\\n{result.stdout}{result.stderr}")
    if failures:
        print("\\n".join(failures), file=sys.stderr)
        return 1
    print("development quality gate passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
