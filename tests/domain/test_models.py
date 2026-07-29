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
    DuplicateGroup,
    Finding,
    Message,
    RenderedReport,
    RunManifest,
    RunOutcome,
    SourceReference,
)


def test_domain_values_are_frozen_and_preserve_run_data() -> None:
    started_at = datetime(2026, 7, 29, tzinfo=UTC)
    values = (
        Message(7, started_at, "body", "https://example.test/7", None, None, None),
        Checkpoint(7),
        AnalysisPolicy("rules-v1", catalogs=MappingProxyType({"enabled": True})),
        AnalysisResult(
            (Finding("rule", "high", "summary", ("evidence",), (SourceReference(7, None),)),),
            "summary",
            (DuplicateGroup(7, (8,), (SourceReference(8, None),)),),
            (7,),
            (8,),
        ),
        RenderedReport("summary", "# report\n", "report.md", "run-7"),
        DeliveryReceipt(summary_message_id=17, document_message_id=18),
        RunManifest("run-7", started_at, None, "rules-v1", 1),
        RunOutcome("delivered", "run-7", Path("report.md"), 7),
    )

    assert values[0].id == 7
    assert values[3].findings[0].source_refs[0].message_id == 7
    assert values[5].document_message_id == 18
    assert values[7].checkpoint == 7
    with pytest.raises(FrozenInstanceError):
        values[0].text = "changed"  # type: ignore[misc]


def test_domain_message_is_implemented_in_the_domain_module() -> None:
    assert Message.__module__ == "mti_digest.domain.models"


def test_delivery_receipt_captures_the_two_delivery_identifiers() -> None:
    receipt = DeliveryReceipt(17, 18, external_id="dry-run")

    assert receipt.summary_message_id == 17
    assert receipt.document_message_id == 18
