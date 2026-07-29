from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

import pytest

from mti_digest.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    Checkpoint,
    DeliveryReceipt,
    Message,
    RenderedReport,
    RunManifest,
    RunOutcome,
)
from mti_digest.models import MessageRecord
from mti_digest.models import RunManifest as LegacyRunManifest


def test_domain_values_are_frozen_and_preserve_run_data() -> None:
    started_at = datetime(2026, 7, 29, tzinfo=UTC)
    values = (
        Message(7, started_at, "body", "https://example.test/7", None, None, None),
        Checkpoint(7),
        AnalysisPolicy("rules-v1", MappingProxyType({"enabled": True})),
        AnalysisResult("summary"),
        RenderedReport("summary", "# report\n", "report.md", "run-7"),
        DeliveryReceipt(summary_message_id=17, document_message_id=18),
        RunManifest("run-7", started_at, None, "rules-v1", 1),
        RunOutcome("delivered", "run-7", Path("report.md"), 7),
    )

    assert values[0].id == 7
    assert values[3].summary == "summary"
    assert values[5].document_message_id == 18
    assert values[7].checkpoint == 7
    with pytest.raises(FrozenInstanceError):
        values[0].text = "changed"  # type: ignore[misc]


def test_domain_message_is_implemented_in_the_domain_module() -> None:
    assert Message.__module__ == "mti_digest.domain.models"


def test_legacy_model_names_reexport_domain_values_for_compatibility() -> None:
    assert MessageRecord is Message
    assert LegacyRunManifest is RunManifest
