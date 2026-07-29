"""Architecture gates for public typed boundaries."""

from __future__ import annotations

import inspect
from collections.abc import Iterable
from dataclasses import fields
from typing import Any, get_args, get_origin, get_type_hints

from mti_digest.application import ports
from mti_digest.composition.application import Application, ApplicationFactory


def _annotation_name(annotation: object) -> str | None:
    if annotation in (Any, object):
        return "Any" if annotation is Any else "object"
    return (
        next(
            (
                found
                for item in get_args(annotation)
                if (found := _annotation_name(item)) is not None
            ),
            None,
        )
        if get_origin(annotation) is not None
        else None
    )


def _public_annotations() -> Iterable[tuple[str, str, str, object]]:
    for name in (
        "MessageSource",
        "RealtimeMessageSource",
        "RecentMessageSource",
        "CheckpointStore",
        "Analyzer",
        "ReportRenderer",
        "ReportStore",
        "ReportPublisher",
        "RunManifestStore",
        "RunLock",
        "RunLockFactory",
    ):
        protocol = getattr(ports, name)
        for method_name, method in inspect.getmembers(protocol, inspect.isfunction):
            hints = get_type_hints(method)
            for argument, annotation in hints.items():
                yield protocol.__module__, name, f"{method_name}.{argument}", annotation
    for method_name, method in inspect.getmembers(ApplicationFactory, inspect.isfunction):
        if not method_name.startswith("_"):
            for argument, annotation in get_type_hints(method).items():
                yield (
                    ApplicationFactory.__module__,
                    "ApplicationFactory",
                    f"{method_name}.{argument}",
                    annotation,
                )


def test_public_application_contracts_expose_no_any_or_object() -> None:
    violations = [
        f"{module}.{owner}.{member}"
        for module, owner, member, annotation in _public_annotations()
        if _annotation_name(annotation) is not None
    ]
    assert violations == []


def test_application_factory_returns_the_typed_application() -> None:
    assert get_type_hints(ApplicationFactory.create)["return"] is Application


def test_application_does_not_expose_adapter_or_repository_implementations() -> None:
    """Changing an adapter must not change the API consumed by CLI and scripts."""

    assert {field.name for field in fields(Application) if not field.name.startswith("_")} == {
        "config"
    }
