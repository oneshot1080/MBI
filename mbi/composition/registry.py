"""Typed component extension points owned by the composition root."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Generic, Protocol, TypeVar, runtime_checkable

import aiohttp

from mbi.application.incident_ports import OperationalStore
from mbi.application.ports import (
    Analyzer,
    CheckpointStore,
    MaintenanceMessageSource,
    ReportPublisher,
    ReportRenderer,
    ReportStore,
    RunManifestStore,
)
from mbi.configuration.models import ResilienceSettings, ServiceSettings
from mbi.domain.models import Checkpoint, JsonValue
from mbi.errors import ConfigError
from mbi.runtime.dispatch import DispatchPolicy


class DuplicateComponentError(ValueError):
    """Raised when one registry key is registered more than once."""


class ComponentResolutionError(ConfigError):
    """Raised when config selects an unavailable component."""


T = TypeVar("T")


class NamedRegistry(Generic[T]):
    """A local registry. Construction never mutates a module global."""

    def __init__(self, field_path: str) -> None:
        self._field_path = field_path
        self._builders: dict[str, T] = {}

    def register(self, name: str, builder: T) -> None:
        if name in self._builders:
            raise DuplicateComponentError(f"duplicate component {name!r} for {self._field_path}")
        self._builders[name] = builder

    def resolve(self, name: str) -> T:
        try:
            return self._builders[name]
        except KeyError as error:
            kind = self._field_path.rsplit(".", 1)[-1]
            raise ComponentResolutionError(f"unknown {kind}: {name}") from error

    def names(self) -> tuple[str, ...]:
        """Return registered keys for discovery surfaces such as Admin Console."""
        return tuple(sorted(self._builders))


class SourceBuilder(Protocol):
    def __call__(self, settings: Mapping[str, JsonValue]) -> MaintenanceMessageSource: ...


class AnalyzerBuilder(Protocol):
    def __call__(
        self,
        settings: Mapping[str, JsonValue],
        resilience: ResilienceSettings,
        work_directory: Path,
    ) -> Analyzer: ...


class RendererBuilder(Protocol):
    def __call__(self) -> ReportRenderer: ...


class PublisherBuilder(Protocol):
    def __call__(
        self,
        settings: Mapping[str, JsonValue],
        resilience: ResilienceSettings,
        http: aiohttp.ClientSession,
    ) -> ReportPublisher: ...


class CheckpointRepository(CheckpointStore, Protocol):
    def rebase(self, checkpoint: Checkpoint) -> Checkpoint: ...


class StateRepositories(Protocol):
    @property
    def checkpoints(self) -> CheckpointRepository: ...

    @property
    def manifests(self) -> RunManifestStore: ...


@runtime_checkable
class OperationalStateRepositories(StateRepositories, Protocol):
    """State foundation that also owns the incident operational store."""

    @property
    def operational_store(self) -> OperationalStore: ...


class StateStoreBuilder(Protocol):
    def __call__(self, state_dir: Path) -> StateRepositories: ...


class ReportStoreBuilder(Protocol):
    def __call__(self, report_dir: Path, retention_days: int) -> ReportStore: ...


class DispatchPolicyBuilder(Protocol):
    def __call__(self, service: ServiceSettings) -> DispatchPolicy: ...


class ComponentRegistry:
    """All configurable extension points in one explicitly-owned object."""

    def __init__(self) -> None:
        self.sources: NamedRegistry[SourceBuilder] = NamedRegistry("components.source")
        self.analyzers: NamedRegistry[AnalyzerBuilder] = NamedRegistry("components.analyzer")
        self.renderers: NamedRegistry[RendererBuilder] = NamedRegistry("components.renderer")
        self.publishers: NamedRegistry[PublisherBuilder] = NamedRegistry("components.publisher")
        self.state_stores: NamedRegistry[StateStoreBuilder] = NamedRegistry(
            "components.state_store"
        )
        self.report_stores: NamedRegistry[ReportStoreBuilder] = NamedRegistry(
            "components.report_store"
        )
        self.dispatch_policies: NamedRegistry[DispatchPolicyBuilder] = NamedRegistry(
            "service.realtime.dispatch_policy"
        )


__all__ = [
    "AnalyzerBuilder",
    "CheckpointRepository",
    "ComponentRegistry",
    "ComponentResolutionError",
    "DispatchPolicyBuilder",
    "DuplicateComponentError",
    "NamedRegistry",
    "OperationalStateRepositories",
    "PublisherBuilder",
    "RendererBuilder",
    "ReportStoreBuilder",
    "StateRepositories",
    "StateStoreBuilder",
    "SourceBuilder",
]
