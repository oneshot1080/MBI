from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from scripts.production_client import load_application, load_profile_application


def test_load_application_composes_from_the_typed_production_bundle(monkeypatch) -> None:
    config = SimpleNamespace(runtime=SimpleNamespace(state_directory=Path("state")))
    application = object()
    seen: list[object] = []

    monkeypatch.setattr("scripts.production_client.load_production_config", lambda *_: config)
    monkeypatch.setattr("scripts.production_client.create_builtin_registry", lambda: "registry")
    monkeypatch.setattr(
        "scripts.production_client.ApplicationFactory",
        lambda registry, state_dir: seen.append((registry, state_dir))
        or SimpleNamespace(create=lambda received: application if received is config else None),
    )

    assert load_application(Path("production.toml"), {"MTI_API_ID": "1"}) is application
    assert seen == [("registry", Path("state"))]


def test_load_profile_application_delegates_to_composition(monkeypatch) -> None:
    expected_app = object()
    seen: list[object] = []

    def mock_build(profile_id, environ, **kwargs):
        seen.append((profile_id, environ, kwargs))
        return expected_app

    monkeypatch.setattr("scripts.production_client.build_profile_application", mock_build)

    result = load_profile_application("sni", {"VAR": "val"})
    assert result is expected_app
    assert seen == [("sni", {"VAR": "val"}, {"storage_path": None, "base_dir": None})]

