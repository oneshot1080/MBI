"""Typed component extension points owned by the composition root."""

from __future__ import annotations

from pathlib import Path
from typing import Generic, Protocol, TypeVar, runtime_checkable

import aiohttp

from mti_digest.application.incident_ports import OperationalStore
from mti_digest.application.ports import (
    Analyzer,
    CheckpointStore,
    MaintenanceMessageSource,
    ReportPublisher,
    ReportRenderer,
    ReportStore,
    RunManifestStore,
)
from mti_digest.configuration.models import ProductionConfig
from mti_digest.domain.models import Checkpoint
from mti_digest.runtime.dispatch import DispatchPolicy


class DuplicateComponentError(ValueError):
    """Raised when one registry key is registered more than once."""


class ComponentResolutionError(ValueError):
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
            raise ComponentResolutionError(
                f"unknown component at {self._field_path}: {name!r}"
            ) from error


class SourceBuilder(Protocol):
    def __call__(self, config: ProductionConfig) -> MaintenanceMessageSource: ...


class AnalyzerBuilder(Protocol):
    def __call__(self, config: ProductionConfig) -> Analyzer: ...


class RendererBuilder(Protocol):
    def __call__(self, config: ProductionConfig) -> ReportRenderer: ...


class PublisherBuilder(Protocol):
    def __call__(
        self, config: ProductionConfig, http: aiohttp.ClientSession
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
    def __call__(self, config: ProductionConfig) -> DispatchPolicy: ...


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
