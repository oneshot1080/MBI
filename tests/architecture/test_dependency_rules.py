from __future__ import annotations

import ast
from pathlib import Path


ROOT = Path(__file__).parents[2]


def _imports(relative_path: Path) -> set[str]:
    tree = ast.parse(relative_path.read_text(encoding="utf-8"))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    return imports


def test_domain_and_application_do_not_depend_on_adapters_or_deployment() -> None:
    for package in (ROOT / "mti_digest" / "domain", ROOT / "mti_digest" / "application"):
        for path in package.rglob("*.py"):
            imports = _imports(path)
            assert not any(name.startswith("mti_digest.adapters") for name in imports), path
            assert not any(name.startswith("mti_digest.deployment") for name in imports), path


def test_adapters_do_not_depend_on_application_or_deployment() -> None:
    for path in (ROOT / "mti_digest" / "adapters").rglob("*.py"):
        imports = _imports(path)
        assert not any(name.startswith("mti_digest.application") for name in imports), path
        assert not any(name.startswith("mti_digest.deployment") for name in imports), path
