from __future__ import annotations

from pathlib import Path

import pytest

from mti_digest.adapters.analysis.codex import RetryingAnalysisBackend
from mti_digest.application.analysis_pipeline import ExtractionCall
from mti_digest.application.stages import MessageChunk
from mti_digest.domain.models import AnalysisPolicy
from mti_digest.errors import AnalysisError


@pytest.mark.asyncio
async def test_retry_policy_retries_transport_failure_without_owning_validation(
    tmp_path: Path,
) -> None:
    class FlakyTransport:
        def __init__(self) -> None:
            self.calls = 0

        async def extract(self, call: ExtractionCall, artifacts: Path) -> dict[str, object]:
            self.calls += 1
            if self.calls == 1:
                raise AnalysisError("temporary transport failure")
            return {"accounts": []}

        async def synthesize(self, call, artifacts: Path) -> dict[str, object]:
            return {}

    transport = FlakyTransport()
    backend = RetryingAnalysisBackend(transport, attempts=2)

    payload = await backend.extract(
        ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path
    )

    assert payload == {"accounts": []}
    assert transport.calls == 2


def test_normalize_extraction_reconciles_matched_without_rule_ids():
    from mti_digest.adapters.analysis.codex import CodexCliAnalyzer

    payload = {
        "accounts": {
            "101": {
                "message_id": 101,
                "disposition": "matched",
                "matched_rule_ids": [],
            },
            "102": {
                "message_id": 102,
                "disposition": "excluded",
                "matched_rule_ids": ["some-rule"],
            },
            "103": {
                "message_id": 103,
                "disposition": "matched",
                "matched_rule_ids": ["valid-rule"],
            },
        }
    }
    normalized = CodexCliAnalyzer._normalize_extraction(payload)
    accounts = normalized["accounts"]
    assert accounts[0]["message_id"] == 101
    assert accounts[0]["disposition"] == "excluded"
    assert accounts[0]["matched_rule_ids"] == []

    assert accounts[1]["message_id"] == 102
    assert accounts[1]["disposition"] == "excluded"
    assert accounts[1]["matched_rule_ids"] == []

    assert accounts[2]["message_id"] == 103
    assert accounts[2]["disposition"] == "matched"
    assert accounts[2]["matched_rule_ids"] == ["valid-rule"]

