from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from mti_digest.application.analysis_pipeline import (
    AnalysisPipeline,
    ExtractionCall,
    SynthesisCall,
)
from mti_digest.application.stages import MessageChunk
from mti_digest.domain.models import AnalysisPolicy, BatchWindow, Message


def _message(message_id: int, text: str = "evidence") -> Message:
    return Message(message_id, datetime(2026, 7, 29, tzinfo=UTC), text, None, None, None, None)


class RecordingBackend:
    def __init__(self) -> None:
        self.extraction_calls: list[ExtractionCall] = []
        self.synthesis_calls: list[SynthesisCall] = []

    async def extract(self, call: ExtractionCall, artifacts: Path) -> dict[str, object]:
        self.extraction_calls.append(call)
        assert artifacts.parent.name == "extract"
        return {
            "accounts": [
                {
                    "message_id": message.id,
                    "disposition": "excluded",
                    "matched_rule_ids": [],
                    "evidence": ["No matching configured rule."],
                    "observation": {
                        "event_type": "generic",
                        "identifiers": [],
                        "actors": [],
                        "malware": [],
                        "victims": [],
                        "vendors_products": [],
                        "event_time": None,
                        "facts": [
                            {
                                "type": "no_match",
                                "value": "No matching configured rule.",
                                "claim_status": "unverified",
                                "evidence": [f"message:{message.id}"],
                            }
                        ],
                        "impact": [],
                        "exploitation": [],
                        "source_role": "unknown",
                        "confidence": 0.5,
                    },
                }
                for message in call.chunk.messages
            ]
        }

    async def synthesize(self, call: SynthesisCall, artifacts: Path) -> dict[str, object]:
        self.synthesis_calls.append(call)
        assert artifacts.name == "synthesize"
        return {
            "contract_version": "v1",
            "processed_message_ids": list(call.expected_message_ids),
            "excluded_message_ids": [],
            "duplicate_groups": [],
            "overview": "No findings.",
            "findings": [],
        }


@pytest.mark.asyncio
async def test_pipeline_accounts_for_every_message_once_across_chunked_provider_calls(
    tmp_path: Path,
) -> None:
    backend = RecordingBackend()
    pipeline = AnalysisPipeline(backend)
    messages = (_message(1), _message(2), _message(3))

    result = await pipeline.analyze(
        messages,
        AnalysisPolicy("rules-hash"),
        BatchWindow(messages_per_batch=2, max_characters=10_000),
        tmp_path / "run",
    )

    assert result.processed_message_ids == (1, 2, 3)
    assert [
        tuple(message.id for message in call.chunk.messages) for call in backend.extraction_calls
    ] == [(1, 2), (3,)]
    assert backend.synthesis_calls[0].expected_message_ids == (1, 2, 3)


@pytest.mark.asyncio
async def test_pipeline_rejects_unreadable_analyzer_marker_before_synthesis(tmp_path: Path) -> None:
    class UnreadableBackend(RecordingBackend):
        async def extract(self, call: ExtractionCall, artifacts: Path) -> dict[str, object]:
            return {
                "accounts": [
                    {
                        "message_id": message.id,
                        "disposition": "excluded",
                        "matched_rule_ids": [],
                        "evidence": ["Input content unavailable"],
                        "observation": {
                            "event_type": "generic",
                            "identifiers": [],
                            "actors": [],
                            "malware": [],
                            "victims": [],
                            "vendors_products": [],
                            "event_time": None,
                            "facts": [
                                {
                                    "type": "no_match",
                                    "value": "Input content unavailable",
                                    "claim_status": "unverified",
                                    "evidence": [f"message:{message.id}"],
                                }
                            ],
                            "impact": [],
                            "exploitation": [],
                            "source_role": "unknown",
                            "confidence": 0.5,
                        },
                    }
                    for message in call.chunk.messages
                ]
            }

    pipeline = AnalysisPipeline(UnreadableBackend())

    with pytest.raises(Exception, match="unsupported analyzer evidence"):
        await pipeline.analyze(
            (_message(1),), AnalysisPolicy("rules-hash"), BatchWindow(10, 10_000), tmp_path / "run"
        )


@pytest.mark.asyncio
async def test_extract_preserves_observations_in_chunk_results(tmp_path: Path) -> None:
    backend = RecordingBackend()
    pipeline = AnalysisPipeline(backend)
    chunk = MessageChunk((_message(101), _message(102)))

    result = await pipeline.extract(chunk, AnalysisPolicy("rules-hash"), tmp_path / "run")

    assert result.message_ids == (101, 102)
    assert len(result.observations) == 2
    assert result.observations[0].message_id == 101
    assert result.observations[1].message_id == 102

