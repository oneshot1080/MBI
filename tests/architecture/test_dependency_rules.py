from __future__ import annotations

import ast
from pathlib import Path
from typing import get_type_hints


ROOT = Path(__file__).parents[2]


def _resolve_import(module_name: str, level: int, imported_module: str | None) -> str:
    package_parts = module_name.rsplit(".", 1)[0].split(".")
    base = package_parts[: len(package_parts) - level + 1]
    return ".".join((*base, *(imported_module or "").split("."))).rstrip(".")


def _module_name(relative_path: Path) -> str:
    parts = relative_path.relative_to(ROOT).with_suffix("").parts
    return ".".join(parts)


def _imports(relative_path: Path) -> set[str]:
    tree = ast.parse(relative_path.read_text(encoding="utf-8"))
    module_name = _module_name(relative_path)
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(
                _resolve_import(module_name, node.level, node.module) if node.level else node.module
            )
        elif isinstance(node, ast.ImportFrom) and node.level:
            base = _resolve_import(module_name, node.level, None)
            imports.update(f"{base}.{alias.name}" for alias in node.names)
    return imports


def test_domain_and_application_do_not_depend_on_adapters_or_deployment() -> None:
    for package in (ROOT / "mti_digest" / "domain", ROOT / "mti_digest" / "application"):
        for path in package.rglob("*.py"):
            imports = _imports(path)
            assert not any(name.startswith("mti_digest.adapters") for name in imports), path
            assert not any(name.startswith("mti_digest.deployment") for name in imports), path


def test_domain_and_application_do_not_depend_on_legacy_models() -> None:
    for package in (ROOT / "mti_digest" / "domain", ROOT / "mti_digest" / "application"):
        for path in package.rglob("*.py"):
            imports = _imports(path)
            assert "mti_digest.models" not in imports, path


def test_adapters_do_not_depend_on_application_or_deployment() -> None:
    for path in (ROOT / "mti_digest" / "adapters").rglob("*.py"):
        imports = _imports(path)
        assert not any(name.startswith("mti_digest.application") for name in imports), path
        assert not any(name.startswith("mti_digest.deployment") for name in imports), path


def test_relative_imports_are_normalized_before_layer_checks() -> None:
    assert (
        _resolve_import("mti_digest.application.process_messages", 2, "adapters")
        == "mti_digest.adapters"
    )


def test_triggered_and_realtime_share_the_application_processor_core() -> None:
    from mti_digest.application.process_messages import ProcessMessagesUseCase
    from mti_digest.runtime.realtime import RealtimeRuntime
    from mti_digest.runtime.triggered import TriggeredRuntime

    assert get_type_hints(TriggeredRuntime)["processor"] is ProcessMessagesUseCase
    assert get_type_hints(RealtimeRuntime)["processor"] is ProcessMessagesUseCase


def test_composition_root_loads_settings_and_runtime_config_from_one_path(
    monkeypatch, tmp_path
) -> None:
    from mti_digest import bootstrap

    config_path = tmp_path / "production.toml"
    settings = object()
    config = object()
    calls: list[Path] = []

    class FakeFactory:
        def __init__(self, _registry, _state_dir):
            pass

        def create(self, _settings, _config):
            return "components"

    monkeypatch.setattr(bootstrap, "load_settings", lambda path: calls.append(path) or settings)
    monkeypatch.setattr(
        bootstrap, "load_config", lambda path, _environ: calls.append(path) or config
    )
    monkeypatch.setattr(bootstrap, "ApplicationFactory", FakeFactory)

    application = bootstrap.build_application(config_path, {}, state_dir=tmp_path / "state")

    assert application.settings is settings
    assert application.config is config
    assert calls == [config_path, config_path]
