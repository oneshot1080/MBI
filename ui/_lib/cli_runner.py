"""Run CLI operations in-process and capture output plus exit code."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from io import StringIO

from ui._lib.contracts import UiResult
from ui._lib.redaction import redact_result, redact_text
from ui._lib.secrets import SECRET_NAMES


def run_cli(argv: Sequence[str], environ: Mapping[str, str] | None = None) -> UiResult:
    """Execute the operational CLI and return display-safe output."""
    from mti_digest.cli import CliDependencies, main

    stdout = StringIO()
    stderr = StringIO()
    merged = dict(os.environ) if environ is None else dict(environ)
    deps = CliDependencies(environ=merged, stdout=stdout, stderr=stderr)
    code = main(list(argv), deps=deps)
    secrets = {name: merged[name] for name in SECRET_NAMES if merged.get(name)}
    return redact_result(code, stdout.getvalue(), stderr.getvalue(), secrets)


def format_command(argv: Sequence[str]) -> str:
    """Render the equivalent terminal command for a CLI invocation."""
    parts = ["uv", "run", "python", "-m", "mti_digest", *(str(item) for item in argv)]
    secrets = {name: os.environ[name] for name in SECRET_NAMES if os.environ.get(name)}
    return redact_text(" ".join(parts), secrets)
