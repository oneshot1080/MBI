from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_domain_and_application_do_not_import_adapters_or_deployment() -> None:
    forbidden = ("mbi.adapters", "mbi.deployment", "mbi_api", "ui", "sqlite3", "tomllib")
    for package in ("domain", "application"):
        for path in (ROOT / "mbi" / package).rglob("*.py"):
            imported = _imported_modules(path)
            for mod in imported:
                assert not any(
                    mod == name or mod.startswith(f"{name}.") for name in forbidden
                ), f"{path} imports forbidden module {mod!r}"


def test_domain_has_zero_outer_mbi_layer_imports() -> None:
    forbidden = ("mbi.application", "mbi.adapters", "mbi.configuration", "mbi.composition", "mbi.runtime")
    for path in (ROOT / "mbi" / "domain").rglob("*.py"):
        imported = _imported_modules(path)
        for mod in imported:
            assert not any(
                mod == name or mod.startswith(f"{name}.") for name in forbidden
            ), f"{path} imports outer layer {mod!r}"


def test_runtime_does_not_import_ui_or_api_layers() -> None:
    forbidden = ("ui", "mbi_api")
    for path in (ROOT / "mbi" / "runtime").rglob("*.py"):
        imported = _imported_modules(path)
        for mod in imported:
            assert not any(
                mod == name or mod.startswith(f"{name}.") for name in forbidden
            ), f"{path} imports presentation layer {mod!r}"


def test_cli_delegates_provider_construction_to_the_composition_root() -> None:
    text = (ROOT / "mbi" / "cli.py").read_text(encoding="utf-8")

    assert "from mbi.composition.application import build_application" in text
    assert "TelegramPublisher" not in text
    assert "TelegramSource" not in text
    assert "CodexRunner" not in text


def test_rbac_blocks_operator_from_mutating_legacy_config_routes() -> None:
    from mbi_api.auth.rbac import rbac_enforcer

    assert rbac_enforcer.is_allowed("operator", "/api/config/files", "GET")
    assert rbac_enforcer.is_allowed("operator", "/api/config/file", "GET")
    assert not rbac_enforcer.is_allowed("operator", "/api/config/file", "PUT")
    assert rbac_enforcer.is_allowed("admin", "/api/config/file", "PUT")


def test_session_realtime_telegram_config_isolates_profiles() -> None:
    from mbi.runtime.session_realtime import SessionRealtimeManager

    env = {
        "MTI_BOT_TOKEN": "mti-secret-token",
        "MTI_DESTINATION_CHAT": "-100111",
        "X_MTI_NEWS_BOT_TOKEN": "x-news-token",
        "X_MTI_NEWS_DESTINATION_CHAT": "-100222",
    }
    manager = SessionRealtimeManager(("mti", "sni", "x-mti-news"), env)

    mti_cfg = manager._resolve_telegram_config("mti")
    assert mti_cfg is not None
    assert mti_cfg.bot_token == "mti-secret-token"

    x_cfg = manager._resolve_telegram_config("x-mti-news")
    assert x_cfg is not None
    assert x_cfg.bot_token == "x-news-token"
    assert x_cfg.destination_chat == "-100222"

    # Unconfigured profile ('sni') must not leak MTI credentials
    sni_cfg = manager._resolve_telegram_config("sni")
    assert sni_cfg is None


