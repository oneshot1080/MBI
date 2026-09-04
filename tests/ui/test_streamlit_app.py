"""AppTest coverage for the Streamlit admin UI entrypoint."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ui._lib import checkout as checkout_lib
from ui._lib import config_bundle as config_bundle_lib
from ui._lib import operations as operations_lib
from ui._lib.checkout import ConfigPreview
from ui._lib.contracts import UiOperation, UiResult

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


def test_operations_page_uses_one_closed_registry_selection() -> None:
    app = _app().run()
    app.switch_page("app_pages/operations.py").run()

    assert not app.exception
    assert [item.label for item in app.radio] == ["Operation"]
    assert [item.label for item in app.button] == ["Run selected operation"]
    assert not app.checkbox
    assert app.text[0].value == "status --config config/production.toml"


def test_operations_page_requires_registry_confirmation_for_real_run() -> None:
    app = _app().run()
    app.switch_page("app_pages/operations.py").run()
    app.radio[0].set_value("run").run()

    assert not app.exception
    assert [item.label for item in app.checkbox] == ["I confirm the displayed operation impact"]


def test_operations_page_hides_unexpected_execution_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_operation(*_args: object, **_kwargs: object) -> UiResult:
        raise OSError("secret output at C:/private/config")

    monkeypatch.setattr(operations_lib, "execute_registered_operation", fail_operation)
    app = _app().run()
    app.switch_page("app_pages/operations.py").run()
    app.button[0].click().run()

    assert not app.exception
    assert [item.value for item in app.error] == ["Status check could not be completed."]
    assert all(
        "secret output" not in item.value and "C:/private" not in item.value for item in app.error
    )


def test_operations_page_renders_only_typed_operation_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        operations_lib,
        "execute_registered_operation",
        lambda *_args, **_kwargs: UiResult(UiOperation.STATUS, succeeded=True),
    )
    app = _app().run()
    app.switch_page("app_pages/operations.py").run()
    app.button[0].click().run()

    assert not app.exception
    assert [item.value for item in app.success] == ["Status check completed."]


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
    assert [item.label for item in app.checkbox] == [
        "I confirm this validated change should be activated"
    ]
    assert [item.label for item in app.button] == [
        "Validate proposed change",
        "Save validated change",
    ]


def test_config_bundle_renders_fixed_preview_success_before_activation(
    monkeypatch: object,
) -> None:
    monkeypatch.setattr(  # type: ignore[union-attr]
        checkout_lib,
        "validate_config_change",
        lambda *_args: ConfigPreview("service.toml", "a" * 64),
    )
    app = _app().run()
    app.switch_page("app_pages/config_bundle.py").run()
    app.button[0].click().run()

    assert not app.exception
    assert [item.value for item in app.success] == ["Configuration validation completed."]


def test_config_bundle_hides_unexpected_preview_failure(monkeypatch: object) -> None:
    def fail_preview(*_args: object) -> ConfigPreview:
        raise OSError("secret output at C:/private/config")

    monkeypatch.setattr(  # type: ignore[union-attr]
        checkout_lib,
        "validate_config_change",
        fail_preview,
    )
    app = _app().run()
    app.switch_page("app_pages/config_bundle.py").run()
    app.button[0].click().run()

    assert not app.exception
    messages = [item.value for item in app.error]
    assert messages == ["Configuration validation failed."]
    assert all(
        "secret output" not in message and "C:/private" not in message for message in messages
    )


@pytest.mark.parametrize(
    "attribute", ["declared_members", "read_bundle_file", "is_safe_config_text"]
)
def test_config_bundle_hides_unexpected_initialization_failures(
    monkeypatch: object, attribute: str
) -> None:
    def fail_initialization(*_args: object) -> object:
        raise OSError("secret output at C:/private/config")

    monkeypatch.setattr(config_bundle_lib, attribute, fail_initialization)  # type: ignore[union-attr]
    app = _app().run()
    app.switch_page("app_pages/config_bundle.py").run()

    assert not app.exception
    messages = [item.value for item in app.error]
    assert messages == ["Configuration bundle could not be loaded."]
    assert all(
        "secret output" not in message and "C:/private" not in message for message in messages
    )
