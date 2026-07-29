"""Layering gates for the restructured application."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
LEGACY_MODULES = {
    "models.py",
    "source.py",
    "codex.py",
    "chunking.py",
    "validation.py",
    "report.py",
    "publisher.py",
    "state.py",
    "pipeline.py",
    "config.py",
}


def _imports(path: Path) -> set[str]:
    return {
        alias.name
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        for alias in getattr(node, "names", ())
        if isinstance(node, (ast.Import, ast.ImportFrom))
    }


def test_legacy_modules_are_absent_from_the_production_package() -> None:
    assert not {path.name for path in (ROOT / "mti_digest").glob("*.py")} & LEGACY_MODULES


def test_domain_and_application_do_not_depend_on_adapters() -> None:
    violations = [
        str(path)
        for package in ("domain", "application")
        for path in (ROOT / "mti_digest" / package).rglob("*.py")
        if any(name.startswith("mti_digest.adapters") for name in _imports(path))
    ]
    assert violations == []


def test_only_the_composition_root_selects_concrete_adapters() -> None:
    violations = [
        str(path)
        for path in (ROOT / "mti_digest").rglob("*.py")
        if path.parts[-2] not in {"composition", "adapters"}
        and any(name.startswith("mti_digest.adapters") for name in _imports(path))
    ]
    assert violations == []
