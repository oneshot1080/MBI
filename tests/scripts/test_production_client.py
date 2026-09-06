from __future__ import annotations

from pathlib import Path

import pytest

from scripts.production_client import load_application, load_profile_application


def test_load_application_raises_not_implemented() -> None:
    with pytest.raises(NotImplementedError):
        load_application(Path("production.toml"), {"MTI_API_ID": "1"})


def test_load_profile_application_delegates_to_composition(monkeypatch) -> None:
    expected_app = object()
    seen: list[object] = []

    def mock_build(profile_id, environ, **kwargs):
        seen.append((profile_id, environ, kwargs))
        return expected_app

    monkeypatch.setattr("scripts.production_client.build_profile_application", mock_build)

    result = load_profile_application("sni", {"VAR": "val"})
    assert result is expected_app
    assert seen == [("sni", {"VAR": "val"}, {"config_root": Path("config/profiles")})]
