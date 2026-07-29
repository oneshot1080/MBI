"""Quality gates for public application contracts.

The allowlist is deliberately per annotation, so a new ``Any``/``object``
cannot hide behind a package-wide ignore.
"""

from __future__ import annotations

import inspect
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any, get_type_hints

from mti_digest.application import ports
from mti_digest.application.digest_processor import DigestProcessor
from mti_digest.composition.factory import ApplicationComponents, ApplicationFactory
from mti_digest.composition.registry import ComponentRegistry
from mti_digest.pipeline import DigestPipeline

ROOT = Path(__file__).parents[2]
PRODUCTION_PACKAGES = ("domain", "application", "configuration", "composition")
# No current exception is needed. Future exceptions must name the owning task
# and reason here instead of relaxing the module budget globally.
MODULE_LINE_EXCEPTIONS: dict[str, tuple[str, str]] = {}


@dataclass(frozen=True)
class BaselineException:
    module: str
    symbol: str
    member: str
    annotation: str
    reason: str
    owner_task: str


# Temporary debt accepted only until the named follow-up tasks replace these
# contracts. Add a new entry only with a concrete owner and removal reason.
BASELINE_EXCEPTIONS: tuple[BaselineException, ...] = (
    BaselineException(
        "mti_digest.application.ports",
        "ReportStore",
        "write.return",
        "object",
        "Report path contract is still legacy-shaped; replace with a domain path type.",
        "Task 5",
    ),
    BaselineException(
        "mti_digest.application.ports",
        "ReportPublisher",
        "publish.report_path",
        "object",
        "Publisher path contract is still legacy-shaped; replace with a domain path type.",
        "Task 5",
    ),
    *(
        BaselineException(
            "mti_digest.composition.factory",
            "ApplicationComponents",
            field,
            "object",
            "Composition boundary retains legacy provider-neutral debt until ports are typed.",
            "Task 6",
        )
        for field in ("source", "analyzer", "publisher_builder", "checkpoint_store")
    ),
)


def _annotation_name(annotation: object) -> str | None:
    if annotation is Any:
        return "Any"
    if annotation is object:
        return "object"
    return None


def _public_annotations() -> Iterable[tuple[str, str, str, object]]:
    for name in (
        "MessageSource",
        "RealtimeMessageSource",
        "CheckpointStore",
        "Analyzer",
        "ReportRenderer",
        "ReportStore",
        "ReportPublisher",
    ):
        protocol = getattr(ports, name)
        for method_name, method in inspect.getmembers(protocol, predicate=inspect.isfunction):
            signature = inspect.signature(method)
            method_hints = get_type_hints(method)
            for parameter_name, parameter in signature.parameters.items():
                if parameter_name != "self" and parameter_name in method_hints:
                    yield (
                        ports.__name__,
                        name,
                        f"{method_name}.{parameter_name}",
                        method_hints[parameter_name],
                    )
            if "return" in method_hints:
                yield ports.__name__, name, f"{method_name}.return", method_hints["return"]

    component_hints = get_type_hints(ApplicationComponents)
    for field_name, annotation in component_hints.items():
        yield ApplicationComponents.__module__, "ApplicationComponents", field_name, annotation


def _violations() -> list[str]:
    allowed = {
        (item.module, item.symbol, item.member, item.annotation) for item in BASELINE_EXCEPTIONS
    }
    violations: list[str] = []
    for module, symbol, member, annotation in _public_annotations():
        name = _annotation_name(annotation)
        if name is not None and (module, symbol, member, name) not in allowed:
            violations.append(f"{module}.{symbol}.{member}: {name}")
    return violations


def test_public_ports_and_components_have_no_unapproved_any_or_object() -> None:
    assert _violations() == []


def test_application_factory_public_return_contracts_are_real_types() -> None:
    expected = {
        "create": ApplicationComponents,
        "create_legacy_pipeline": DigestPipeline,
        "create_bootstrap_pipeline": DigestPipeline,
        "create_digest_processor": DigestProcessor,
    }
    for name, expected_type in expected.items():
        actual = get_type_hints(getattr(ApplicationFactory, name))["return"]
        assert actual is expected_type, name

    assert (
        get_type_hints(import_module("mti_digest.composition.factory").create_builtin_registry)[
            "return"
        ]
        is ComponentRegistry
    )


def test_allowlist_entries_identify_a_removal_owner_and_reason() -> None:
    assert BASELINE_EXCEPTIONS
    for exception in BASELINE_EXCEPTIONS:
        assert exception.owner_task.startswith("Task ")
        assert exception.reason


def test_production_modules_stay_within_the_three_hundred_line_budget() -> None:
    violations: list[str] = []
    for package in PRODUCTION_PACKAGES:
        for path in (ROOT / "mti_digest" / package).rglob("*.py"):
            relative = path.relative_to(ROOT).as_posix()
            line_count = len(path.read_text(encoding="utf-8").splitlines())
            if line_count > 300 and relative not in MODULE_LINE_EXCEPTIONS:
                violations.append(f"{relative}: {line_count} lines")
    assert violations == []
