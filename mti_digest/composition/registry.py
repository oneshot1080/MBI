"""Typed, local component registries used by the composition root."""

from __future__ import annotations

from collections.abc import Callable
from typing import Generic, TypeVar

T = TypeVar("T")


class DuplicateComponentError(ValueError):
    """Raised when one registry key is registered more than once."""


class ComponentResolutionError(ValueError):
    """Raised when config selects an unavailable component."""


class BuilderRegistry(Generic[T]):
    """A small registry with no global mutation or import-time registration."""

    def __init__(self, field_path: str) -> None:
        self._field_path = field_path
        self._builders: dict[str, Callable[..., T]] = {}

    def register(self, name: str, builder: Callable[..., T]) -> None:
        if name in self._builders:
            raise DuplicateComponentError(f"duplicate component {name!r} for {self._field_path}")
        self._builders[name] = builder

    def resolve(self, name: str) -> Callable[..., T]:
        try:
            return self._builders[name]
        except KeyError as error:
            raise ComponentResolutionError(
                f"unknown component at {self._field_path}: {name!r}"
            ) from error


class ComponentRegistry:
    """All selectable concrete kinds, owned by one composition root."""

    def __init__(self) -> None:
        self.sources: BuilderRegistry[object] = BuilderRegistry("components.source")
        self.analyzers: BuilderRegistry[object] = BuilderRegistry("components.analyzer")
        self.publishers: BuilderRegistry[object] = BuilderRegistry("components.publisher")
        self.state_stores: BuilderRegistry[object] = BuilderRegistry("components.state_store")
