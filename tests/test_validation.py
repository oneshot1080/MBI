from __future__ import annotations

from pathlib import Path

import pytest
from jsonschema import ValidationError

from mti_digest.validation import validate_extraction, validate_synthesis


@pytest.fixture
def schema_dir() -> Path:
    return Path(__file__).parents[1] / "mti_digest" / "schemas"


def extraction_payload(*, message_id: int = 1, rule_id: str = "vulnerability-high"):
    return {
        "accounts": [
            {
                "message_id": message_id,
                "disposition": "matched",
                "matched_rule_ids": [rule_id],
                "evidence": ["CVE-2026-0001 is explicitly named."],
            }
        ]
    }


def synthesis_payload(*, processed_ids: list[int], matched_rule_ids: list[str] | None = None):
    return {
        "processed_message_ids": processed_ids,
        "excluded_message_ids": [],
        "duplicate_groups": [],
        "overview": "One verified vulnerability report.",
        "findings": [
            {
                "rule_id": rule_id,
                "priority": "high",
                "summary": "A reported vulnerability requires review.",
                "evidence": ["https://t.me/example/1"],
            }
            for rule_id in (matched_rule_ids or [])
        ],
        "counts": {"processed": len(processed_ids), "excluded": 0, "duplicates": 0, "findings": len(matched_rule_ids or [])},
    }


def test_extraction_accepts_complete_known_accounting(schema_dir: Path):
    result = validate_extraction(extraction_payload(), {1}, {"vulnerability-high"}, schema_dir)

    assert result.message_ids == (1,)


def test_extraction_rejects_duplicate_message_account(schema_dir: Path):
    payload = extraction_payload()
    payload["accounts"].append(payload["accounts"][0].copy())

    with pytest.raises(ValidationError, match="duplicated message ids: 1"):
        validate_extraction(payload, {1}, {"vulnerability-high"}, schema_dir)


def test_synthesis_rejects_missing_message_id(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1, 2])

    with pytest.raises(ValidationError, match="missing message ids: 3"):
        validate_synthesis(payload, {1, 2, 3}, {"vulnerability-high"}, schema_dir)


def test_synthesis_rejects_unknown_rule(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1], matched_rule_ids=["invented-rule"])

    with pytest.raises(ValidationError, match="unknown rule id"):
        validate_synthesis(payload, {1}, {"vulnerability-high"}, schema_dir)


def test_synthesis_rejects_ids_accounted_twice(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1])
    payload["excluded_message_ids"] = [1]
    payload["counts"]["excluded"] = 1

    with pytest.raises(ValidationError, match="duplicated message ids: 1"):
        validate_synthesis(payload, {1}, {"vulnerability-high"}, schema_dir)
