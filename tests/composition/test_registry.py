from __future__ import annotations

import pytest

from mti_digest.composition.registry import (
    BuilderRegistry,
    ComponentResolutionError,
    DuplicateComponentError,
)


def test_registry_rejects_duplicate_identifier() -> None:
    registry: BuilderRegistry[object] = BuilderRegistry("source")
    registry.register("telegram", lambda: object())

    with pytest.raises(DuplicateComponentError, match="telegram"):
        registry.register("telegram", lambda: object())


def test_registry_reports_component_path_for_unknown_identifier() -> None:
    registry: BuilderRegistry[object] = BuilderRegistry("components.source")

    with pytest.raises(ComponentResolutionError, match=r"components\.source.*missing"):
        registry.resolve("missing")
