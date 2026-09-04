"""AppTest coverage for the Streamlit admin UI entrypoint."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

ENTRY = str(Path(__file__).resolve().parents[2] / "ui" / "streamlit_app.py")


def _app() -> AppTest:
    return AppTest.from_file(ENTRY, default_timeout=30)


def test_entry_loads_without_exception() -> None:
    app = _app().run()
    assert not app.exception


def test_switch_to_operations_without_exception() -> None:
    app = _app().run()
    assert not app.exception
    app.switch_page("app_pages/operations.py").run()
    assert not app.exception


def test_switch_to_incidents_without_exception() -> None:
    app = _app().run()
    assert not app.exception
    app.switch_page("app_pages/incidents.py").run()
    assert not app.exception


def test_switch_to_config_bundle_without_exception() -> None:
    app = _app().run()
    assert not app.exception
    app.switch_page("app_pages/config_bundle.py").run()
    assert not app.exception


def test_config_bundle_renders_only_controlled_editor_inputs() -> None:
    app = _app().run()
    app.switch_page("app_pages/config_bundle.py").run()

    assert [item.label for item in app.selectbox] == ["Configuration member", "Activation"]
    assert [item.label for item in app.text_area] == ["TOML member", "Validated difference"]
    assert [item.label for item in app.checkbox] == ["I confirm this validated change should be activated"]
    assert [item.label for item in app.button] == ["Save validated change"]
