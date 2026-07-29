from __future__ import annotations

from collections.abc import Callable

import pytest

from mti_digest.composition.registry import (
    NamedRegistry,
    ComponentResolutionError,
    DuplicateComponentError,
)


def test_registry_rejects_duplicate_identifier() -> None:
    registry: NamedRegistry[Callable[[], str]] = NamedRegistry("source")
    registry.register("telegram", lambda: "telegram")

    with pytest.raises(DuplicateComponentError, match="telegram"):
        registry.register("telegram", lambda: "telegram")


def test_registry_reports_component_path_for_unknown_identifier() -> None:
    registry: NamedRegistry[Callable[[], str]] = NamedRegistry("components.source")

    with pytest.raises(ComponentResolutionError, match=r"components\.source.*missing"):
        registry.resolve("missing")
