#!/usr/bin/env python3
"""Unified Agent Ops CLI — backwards-compatible entry point.

The implementation now lives in ``scripts/cli/`` (one module per subcommand
domain). This file only bootstraps ``sys.path`` and re-exports ``main`` so that
``python scripts/agent_ops.py ...`` and ``from scripts import agent_ops`` keep
working.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.cli.main import main  # noqa: E402

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
