"""Closed-schema and semantic validation for analyzer JSON results."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator, ValidationError

from mti_digest.domain.models import AnalysisResult, ChunkResult, DuplicateGroup, Finding, SourceReference


def _validate_schema(payload: Mapping[str, Any], schema_name: str, schema_dir: Path) -> None:
    with (schema_dir / schema_name).open(encoding="utf-8") as schema_file:
        schema = json.load(schema_file)
    errors = sorted(Draft202012Validator(schema).iter_errors(payload), key=str)
    if errors:
        raise errors[0]


def _raise(message: str) -> None:
    raise ValidationError(message)


def _validate_known_rules(entries: Iterable[Mapping[str, Any]], enabled_rule_ids: set[str]) -> None:
    entries = tuple(entries)
    unknown = sorted(
        {
            rule_id
            for entry in entries
            for rule_id in (entry.get("rule_id"), *entry.get("matched_rule_ids", []))
            if rule_id is not None and rule_id not in enabled_rule_ids
        }
    )
    if unknown:
        _raise(f"unknown rule id: {', '.join(unknown)}")
    for entry in entries:
        rule_ids = list(entry.get("matched_rule_ids", []))
        duplicated = sorted({rule_id for rule_id in rule_ids if rule_ids.count(rule_id) > 1})
        if duplicated:
            _raise(f"duplicated rule ids: {', '.join(duplicated)}")


_UNSUPPORTED_EVIDENCE_MARKERS = (
    "no message content",
    "input content unavailable",
    "input content could not be inspected",
    "input and rules files could not be read",
    "no supported matching evidence",
    "workspace read-only sandbox failed",
)


def _validate_supported_evidence(accounts: Iterable[Mapping[str, Any]]) -> None:
    for account in accounts:
        for evidence in account.get("evidence", []):
            normalized = str(evidence).casefold()
            if any(marker in normalized for marker in _UNSUPPORTED_EVIDENCE_MARKERS):
                _raise("unsupported analyzer evidence: analyzer could not inspect input")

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
    _validate_supported_evidence(accounts)
    for account in accounts:
        disposition = account["disposition"]
        rule_ids = account["matched_rule_ids"]
        if disposition == "matched" and not rule_ids:
            _raise("matched disposition requires at least one rule id")
        if disposition in {"excluded", "duplicate"} and rule_ids:
            _raise(f"{disposition} disposition cannot have rule ids")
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
    source_links: Mapping[int, str | None] | None = None,
    allowed_priorities: set[str] | None = None,
) -> AnalysisResult:
    """Validate complete cross-chunk accounting and rule references."""
    _validate_schema(payload, "synthesis.schema.json", schema_dir)
    accounted = [*payload["processed_message_ids"], *payload["excluded_message_ids"]]
    _validate_exact_ids(accounted, expected_ids)
    _validate_known_rules(payload["findings"], enabled_rule_ids)
    if allowed_priorities is not None:
        invalid_priorities = sorted({finding["priority"] for finding in payload["findings"] if finding["priority"] not in allowed_priorities})
        if invalid_priorities:
            _raise(f"unknown priority: {', '.join(invalid_priorities)}")
    _validate_counts(payload)
    duplicate_groups = _validate_duplicate_groups(
        payload["duplicate_groups"], expected_ids, source_links
    )
    for finding in payload["findings"]:
        _validate_source_refs(finding["source_refs"], expected_ids, source_links)
    findings = tuple(
        Finding(
            rule_id=finding["rule_id"],
            priority=finding["priority"],
            summary=finding["summary"],
            evidence=tuple(finding["evidence"]),
            source_refs=tuple(_to_source_ref(ref) for ref in finding["source_refs"]),
            confidence=float(finding.get("confidence", 0.0)),
            matched_rule_ids=tuple(finding.get("matched_rule_ids", [finding["rule_id"]])),
            uncertainty=tuple(finding.get("uncertainty", [])),
            recommended_actions=tuple(finding.get("recommended_actions", [])),
            cves=tuple(finding.get("cves", [])),
            cvss=tuple(finding.get("cvss", [])),
            exploitation_status=finding.get("exploitation_status"),
            affected_products=tuple(finding.get("affected_products", [])),
            platforms=tuple(finding.get("platforms", [])),
            regions=tuple(finding.get("regions", [])),
            targets=tuple(finding.get("targets", [])),
            malware_or_actor=tuple(finding.get("malware_or_actor", [])),
        )
        for finding in payload["findings"]
    )
    return AnalysisResult(
        findings=findings,
        summary=payload["overview"],
        duplicate_groups=duplicate_groups,
        processed_message_ids=tuple(payload["processed_message_ids"]),
        excluded_message_ids=tuple(payload["excluded_message_ids"]),
    )


def _to_source_ref(reference: Mapping[str, Any]) -> SourceReference:
    return SourceReference(message_id=reference["message_id"], link=reference["link"])


def _validate_source_refs(
    references: Iterable[Mapping[str, Any]],
    expected_ids: set[int],
    source_links: Mapping[int, str | None] | None,
) -> None:
    refs = list(references)
    _validate_exact_ids((reference["message_id"] for reference in refs), set(reference["message_id"] for reference in refs))
    for reference in refs:
        message_id = reference["message_id"]
        if message_id not in expected_ids:
            _raise(f"unknown source message id: {message_id}")
        if source_links is not None:
            if message_id not in source_links:
                _raise(f"missing source link metadata for message {message_id}")
            if reference["link"] != source_links[message_id]:
                _raise(f"source link does not match message {message_id}")


def _validate_duplicate_groups(
    groups: Iterable[Mapping[str, Any]],
    expected_ids: set[int],
    source_links: Mapping[int, str | None] | None,
) -> tuple[DuplicateGroup, ...]:
    seen_ids: set[int] = set()
    result: list[DuplicateGroup] = []
    for group in groups:
        group_ids = [group["canonical_message_id"], *group["duplicate_message_ids"]]
        duplicated = sorted({message_id for message_id in group_ids if group_ids.count(message_id) > 1})
        if duplicated:
            _raise(f"duplicated duplicate message ids: {', '.join(map(str, duplicated))}")
        unknown = sorted(set(group_ids) - expected_ids)
        if unknown:
            _raise(f"unknown duplicate message ids: {', '.join(map(str, unknown))}")
        overlap = sorted(seen_ids.intersection(group_ids))
        if overlap:
            _raise(f"overlapping duplicate message ids: {', '.join(map(str, overlap))}")
        seen_ids.update(group_ids)
        refs = group["source_refs"]
        ref_ids = {reference["message_id"] for reference in refs}
        if ref_ids != set(group_ids):
            _raise("duplicate group source refs must cover canonical and duplicate message ids")
        _validate_source_refs(refs, expected_ids, source_links)
        result.append(
            DuplicateGroup(
                canonical_message_id=group["canonical_message_id"],
                duplicate_message_ids=tuple(group["duplicate_message_ids"]),
                source_refs=tuple(_to_source_ref(reference) for reference in refs),
            )
        )
    return tuple(result)


def _validate_counts(payload: Mapping[str, Any]) -> None:
    expected = {
        "processed": len(payload["processed_message_ids"]),
        "excluded": len(payload["excluded_message_ids"]),
        "duplicates": sum(len(group["duplicate_message_ids"]) for group in payload["duplicate_groups"]),
        "findings": len(payload["findings"]),
    }
    for name, value in expected.items():
        if payload["counts"][name] != value:
            _raise(f"{name} count does not match actual contents")
