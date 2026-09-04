"""Run CLI operations in-process and capture output plus exit code."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from io import StringIO

from ui._lib.contracts import UiOperation, UiResult


def run_cli(argv: Sequence[str], environ: Mapping[str, str] | None = None) -> UiResult:
    """Execute an allowlisted CLI operation without exposing its streams."""
    from mti_digest.cli import CliDependencies, main

    try:
        operation = UiOperation(argv[0])
    except (IndexError, ValueError) as error:
        raise ValueError("unsupported UI operation") from error

    stdout = StringIO()
    stderr = StringIO()
    merged = dict(os.environ) if environ is None else dict(environ)
    deps = CliDependencies(environ=merged, stdout=stdout, stderr=stderr)
    code = main(list(argv), deps=deps)
    return UiResult(operation=operation, succeeded=(code == 0))
