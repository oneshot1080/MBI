"""Layering gates for the restructured application."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[2]
LEGACY_MODULES = frozenset(
    {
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
)
LEGACY_IMPORTS = frozenset(f"mbi.{module.removesuffix('.py')}" for module in LEGACY_MODULES)


def _tracked_python_and_toml_text() -> str:
    this_file = Path(__file__).resolve()
    try:
        raw = subprocess.check_output(
            ["git", "ls-files", "*.py", "*.toml"],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        )
        paths = [ROOT / line.strip() for line in raw.splitlines() if line.strip()]
        return "\n".join(
            path.read_text(encoding="utf-8")
            for path in paths
            if path.resolve() != this_file and path.is_file()
        )
    except Exception:
        ignored_parts = {
            ".venv",
            "node_modules",
            ".git",
            "__pycache__",
            ".pytest_cache",
            ".ruff_cache",
            "build",
            "dist",
        }
        fallback_paths = (
            path
            for path in (*ROOT.rglob("*.py"), *ROOT.rglob("*.toml"))
            if path.resolve() != this_file
            and not any(part in ignored_parts or part.startswith(".") for part in path.parts)
        )
        return "\n".join(path.read_text(encoding="utf-8") for path in fallback_paths)


def test_platform_uses_mbi_package_name() -> None:
    assert not (ROOT / "mti_digest").exists()
    assert (ROOT / "mbi" / "__main__.py").is_file()
    tracked = _tracked_python_and_toml_text()
    assert "from mti_digest" not in tracked
    assert "import mti_digest" not in tracked


def _imports(path: Path) -> set[str]:
    return {
        alias.name
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        for alias in getattr(node, "names", ())
        if isinstance(node, (ast.Import, ast.ImportFrom))
    }


def _literal_dynamic_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "import_module"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }


def test_legacy_modules_are_absent_from_the_production_package() -> None:
    assert not {path.name for path in (ROOT / "mbi").glob("*.py")} & LEGACY_MODULES
    assert not (ROOT / "mbi" / "adapters" / "processing").exists()


def test_package_and_operational_scripts_do_not_import_legacy_modules() -> None:
    production_paths = [
        *(ROOT / "mbi").rglob("*.py"),
        *(ROOT / "scripts").glob("*.py"),
    ]
    violations = {
        str(path.relative_to(ROOT)): sorted(
            (_imports(path) | _literal_dynamic_imports(path)) & LEGACY_IMPORTS
        )
        for path in production_paths
        if (_imports(path) | _literal_dynamic_imports(path)) & LEGACY_IMPORTS
    }
    assert violations == {}


def test_domain_and_application_do_not_depend_on_adapters() -> None:
    violations = [
        str(path)
        for package in ("domain", "application")
        for path in (ROOT / "mbi" / package).rglob("*.py")
        if any(name.startswith("mbi.adapters") for name in _imports(path))
    ]
    assert violations == []


def test_domain_and_application_do_not_import_sqlite3() -> None:
    violations = [
        str(path)
        for package in ("domain", "application")
        for path in (ROOT / "mbi" / package).rglob("*.py")
        if any(name == "sqlite3" or name.startswith("sqlite3.") for name in _imports(path))
    ]
    assert violations == []


def test_sql_stays_inside_the_state_adapter_package() -> None:
    sql_markers = ("SELECT ", "INSERT ", "UPDATE ", "DELETE FROM", "CREATE TABLE")
    violations = {
        str(path.relative_to(ROOT))
        for path in (ROOT / "mbi").rglob("*.py")
        if not path.is_relative_to(ROOT / "mbi" / "adapters" / "state")
        and any(marker in path.read_text(encoding="utf-8") for marker in sql_markers)
    }
    assert violations == set()


def test_only_the_composition_root_selects_concrete_adapters() -> None:
    violations = [
        str(path)
        for path in (ROOT / "mbi").rglob("*.py")
        if path.parts[-2] not in {"composition", "adapters"}
        and any(name.startswith("mbi.adapters") for name in _imports(path))
    ]
    assert violations == []
