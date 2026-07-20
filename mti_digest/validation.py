"""Closed-schema and semantic validation for analyzer JSON results."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator, ValidationError

from mti_digest.models import ChunkResult, Finding, SynthesisResult


def _validate_schema(payload: Mapping[str, Any], schema_name: str, schema_dir: Path) -> None:
    with (schema_dir / schema_name).open(encoding="utf-8") as schema_file:
        schema = json.load(schema_file)
    errors = sorted(Draft202012Validator(schema).iter_errors(payload), key=str)
    if errors:
        raise errors[0]


def _raise(message: str) -> None:
    raise ValidationError(message)


def _validate_known_rules(entries: Iterable[Mapping[str, Any]], enabled_rule_ids: set[str]) -> None:
    unknown = sorted(
        {
            rule_id
            for entry in entries
            for rule_id in entry.get("matched_rule_ids", [entry.get("rule_id")])
            if rule_id is not None and rule_id not in enabled_rule_ids
        }
    )
    if unknown:
        _raise(f"unknown rule id: {', '.join(unknown)}")


def _validate_exact_ids(actual_ids: Iterable[int], expected_ids: set[int]) -> None:
    ids = list(actual_ids)
    duplicated = sorted({message_id for message_id in ids if ids.count(message_id) > 1})
    missing = sorted(expected_ids - set(ids))
    extra = sorted(set(ids) - expected_ids)
    if duplicated:
        _raise(f"duplicated message ids: {', '.join(map(str, duplicated))}")
    if missing:
        _raise(f"missing message ids: {', '.join(map(str, missing))}")
    if extra:
        _raise(f"unknown message ids: {', '.join(map(str, extra))}")


def validate_extraction(
    payload: Mapping[str, Any],
    expected_ids: set[int],
    enabled_rule_ids: set[str],
    schema_dir: Path,
) -> ChunkResult:
    """Validate complete per-message accounting from one analyzer chunk."""
    _validate_schema(payload, "extraction.schema.json", schema_dir)
    accounts = payload["accounts"]
    _validate_exact_ids((account["message_id"] for account in accounts), expected_ids)
    _validate_known_rules(accounts, enabled_rule_ids)
    return ChunkResult(
        chunk_index=0,
        message_ids=tuple(account["message_id"] for account in accounts),
        content=json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
    )


def validate_synthesis(
    payload: Mapping[str, Any],
    expected_ids: set[int],
    enabled_rule_ids: set[str],
    schema_dir: Path,
) -> SynthesisResult:
    """Validate complete cross-chunk accounting and rule references."""
    _validate_schema(payload, "synthesis.schema.json", schema_dir)
    accounted = [*payload["processed_message_ids"], *payload["excluded_message_ids"]]
    _validate_exact_ids(accounted, expected_ids)
    _validate_known_rules(payload["findings"], enabled_rule_ids)
    findings = tuple(
        Finding(
            rule_id=finding["rule_id"],
            priority=finding["priority"],
            summary=finding["summary"],
            evidence=tuple(finding["evidence"]),
        )
        for finding in payload["findings"]
    )
    return SynthesisResult(findings=findings, summary=payload["overview"])
