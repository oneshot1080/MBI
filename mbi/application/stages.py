"""Typed, provider-neutral stages for transforming analyzer evidence."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import NoReturn, Protocol, TypeVar, cast

from jsonschema import Draft202012Validator

from mbi.application.summary_contract import SummaryContract
from mbi.domain.incidents import ObservationFact, ObservationFeatures
from mbi.domain.models import (
    AnalysisResult,
    ChunkResult,
    DuplicateGroup,
    Finding,
    JsonValue,
    Message,
    SourceReference,
)
from mbi.errors import ValidationError

Input = TypeVar("Input", contravariant=True)
Output = TypeVar("Output", covariant=True)
JsonObject = Mapping[str, object]

GATEKEEPER_FILTERED_BY = "stage1_gatekeeper"
GATEKEEPER_EVIDENCE_MARKER = "Filtered by Stage-1 gatekeeper"


class AnalysisStage(Protocol[Input, Output]):
    """One deterministic transformation in the configured analysis chain."""

    stage_id: str

    async def run(self, value: Input, artifacts: "ArtifactNamespaces") -> Output: ...


@dataclass(frozen=True, slots=True)
class ArtifactNamespaces:
    """Allocate isolated, deterministic directories owned by pipeline stages."""

    root: Path

    def stage(self, stage_id: str, item_id: str | None = None) -> Path:
        if not stage_id.replace("-", "").isalnum():
            raise ValueError(f"invalid analysis stage id: {stage_id!r}")
        path = self.root / stage_id
        if item_id is not None:
            if not item_id.replace("-", "").isalnum():
                raise ValueError(f"invalid analysis artifact id: {item_id!r}")
            path /= item_id
        path.mkdir(parents=True, exist_ok=True)
        return path


@dataclass(frozen=True, slots=True)
class MessageChunk:
    messages: tuple[Message, ...]


def canonical_message_json(message: Message) -> str:
    timestamp = message.timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return json.dumps(
        {
            "forwarded_from": message.forwarded_from,
            "id": message.id,
            "media_type": message.media_type,
            "reply_to_id": message.reply_to_id,
            "text": message.text,
            "timestamp": timestamp,
            "url": message.url,
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def chunk_messages(
    messages: Iterable[Message], max_messages: int, max_characters: int
) -> tuple[MessageChunk, ...]:
    if max_messages <= 0 or max_characters <= 0:
        raise ValueError("max_messages and max_characters must be positive")
    chunks: list[MessageChunk] = []
    current: list[Message] = []
    current_size = 0
    for message in messages:
        size = len(canonical_message_json(message).encode("utf-8"))
        if current and (len(current) == max_messages or current_size + size > max_characters):
            chunks.append(MessageChunk(tuple(current)))
            current, current_size = [], 0
        current.append(message)
        current_size += size
    if current:
        chunks.append(MessageChunk(tuple(current)))
    return tuple(chunks)


def validate_extraction(
    payload: JsonObject,
    expected_ids: set[int],
    enabled_rule_ids: set[str],
    schema_dir: Path,
    rule_priorities: Mapping[str, str] | None = None,
    priority_ranks: Mapping[str, int] | None = None,
    rule_admissions: Mapping[str, Mapping[str, tuple[str, ...]]] | None = None,
) -> ChunkResult:
    _validate_schema(payload, "extraction.schema.json", schema_dir)
    accounts = _objects(payload, "accounts")
    _validate_exact_ids((_integer(account, "message_id") for account in accounts), expected_ids)
    _validate_known_rules(accounts, enabled_rule_ids)
    _validate_supported_evidence(accounts)
    for account in accounts:
        disposition = _string(account, "disposition")
        rule_ids = _strings(account, "matched_rule_ids")
        if disposition == "matched" and not rule_ids:
            _raise("matched disposition requires at least one rule id")
        if disposition in {"excluded", "duplicate"} and rule_ids:
            _raise(f"{disposition} disposition cannot have rule ids")
    observations = tuple(
        _observation(account, rule_priorities, priority_ranks, rule_admissions) for account in accounts
    )
    return ChunkResult(
        0,
        tuple(_integer(account, "message_id") for account in accounts),
        _json(payload),
        observations,
    )


def _observation(
    account: JsonObject,
    rule_priorities: Mapping[str, str] | None,
    priority_ranks: Mapping[str, int] | None,
    rule_admissions: Mapping[str, Mapping[str, tuple[str, ...]]] | None,
) -> ObservationFeatures:
    message_id = _integer(account, "message_id")
    value = _object(account, "observation")
    event_time = _parse_event_time(value.get("event_time"))
    facts = tuple(_observation_fact(item) for item in _objects(value, "facts"))
    for fact in facts:
        if not fact.evidence or any(not item.strip() for item in fact.evidence):
            _raise("fact evidence must be non-empty")
    confidence_candidate = value["confidence"]
    if isinstance(confidence_candidate, bool) or not isinstance(confidence_candidate, (int, float)):
        raise ValidationError("confidence must be a number")
    confidence = float(confidence_candidate)
    if not 0.0 <= confidence <= 1.0:
        _raise("confidence must be within [0, 1]")
    profile_data = _profile_data(value)
    summary = (_optional_string(value, "summary") or "").strip()
    tags = _normalized_tags(value.get("tags"))
    matched_rules = _strings(account, "matched_rule_ids")
    _validate_rule_admission(matched_rules, profile_data, rule_admissions)
    filtered_by = (
        GATEKEEPER_FILTERED_BY
        if any(
            item.strip().startswith(GATEKEEPER_EVIDENCE_MARKER)
            for item in _strings(account, "evidence")
        )
        else None
    )
    return ObservationFeatures(
        message_id=message_id,
        identifiers=_strings(value, "identifiers"),
        actors=_strings(value, "actors"),
        malware=_strings(value, "malware"),
        victims=_strings(value, "victims"),
        vendors_products=_strings(value, "vendors_products"),
        event_time=event_time,
        facts=facts,
        impact=_strings(value, "impact"),
        exploitation=_strings(value, "exploitation"),
        source_role=_string(value, "source_role"),
        confidence=confidence,
        matched_rule_ids=matched_rules,
        priority=_highest_matched_rule_priority(
            matched_rules, rule_priorities, priority_ranks, tags=tags
        ),
        identity_by_rule=_identity_by_rule(account, matched_rules),
        profile_data=profile_data,
        summary=summary,
        tags=tags,
        filtered_by=filtered_by,
    )


_CRITICAL_ESCALATION_TAGS = frozenset({"kev", "in-the-wild", "zero-day", "rce", "banking", "vietnam"})


def _normalized_tags(raw: object) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        _raise("tags must be an array of strings")
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            _raise("tags must be an array of strings")
        tag = item.strip().casefold()
        if tag and tag not in seen:
            seen.add(tag)
            cleaned.append(tag)
    return tuple(cleaned)


def _profile_data(value: JsonObject) -> Mapping[str, JsonValue]:
    raw = value.get("profile_data", {})
    if not isinstance(raw, Mapping) or not _json_compatible(raw):
        _raise("profile_data must be a JSON-compatible object")
    frozen = _freeze_json(raw)
    if not isinstance(frozen, Mapping):
        _raise("profile_data must be a JSON-compatible object")
    return frozen


def _validate_rule_admission(
    rule_ids: tuple[str, ...],
    profile_data: Mapping[str, object],
    rule_admissions: Mapping[str, Mapping[str, tuple[str, ...]]] | None,
) -> None:
    if rule_admissions is None:
        return
    for rule_id in rule_ids:
        for key, allowed in rule_admissions.get(rule_id, {}).items():
            candidate = profile_data.get(key)
            if not isinstance(candidate, str) or candidate not in allowed:
                _raise(f"rule {rule_id} admission failed: {key}")


def _json_compatible(value: object) -> bool:
    if value is None or isinstance(value, (str, int, bool)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_json_compatible(item) for item in value)
    if isinstance(value, Mapping):
        return all(isinstance(key, str) and _json_compatible(item) for key, item in value.items())
    return False


def _freeze_json(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze_json(item) for item in value)
    return value


_JUNK_IDENTITY_VAL_RE = re.compile(r"^[:\s,;\[\]\{\}\(\)\"\'\\/]+$")
_JUNK_IDENTITY_WORDS = frozenset({
    "none", ":none", "unknown", "invalid", "null", "n/a", ":[]}},", ":[", "[]", "{}"
})


def _identity_by_rule(
    account: JsonObject, matched_rule_ids: tuple[str, ...]
) -> Mapping[str, Mapping[str, str]]:
    raw = account.get("identity_by_rule", {})
    if not isinstance(raw, Mapping):
        return {}
    result: dict[str, Mapping[str, str]] = {}
    for rule_id, identity in raw.items():
        if not isinstance(rule_id, str) or rule_id not in matched_rule_ids or not isinstance(identity, Mapping):
            continue
        values: dict[str, str] = {}
        for key, value in identity.items():
            if not isinstance(key, str) or not isinstance(value, str):
                continue
            k_clean = key.strip()
            v_clean = value.strip()
            if not k_clean or not v_clean or len(v_clean) < 2:
                continue
            if _JUNK_IDENTITY_VAL_RE.match(v_clean) or v_clean.lower() in _JUNK_IDENTITY_WORDS:
                continue
            if any(bad in k_clean for bad in (",", ":[", ":none", ":[]", "]}}")):
                continue
            values[k_clean] = v_clean
        if values:
            result[rule_id] = values
    return result


def _observation_fact(value: JsonObject) -> ObservationFact:
    evidence = _strings(value, "evidence")
    if not evidence:
        _raise("fact evidence must be non-empty")
    return ObservationFact(
        type=_string(value, "type"),
        value=_string(value, "value"),
        claim_status=_string(value, "claim_status"),
        evidence=evidence,
        fact_id=_optional_string(value, "fact_id"),
        supersedes=_optional_string(value, "supersedes"),
        retracts=_optional_string(value, "retracts"),
    )


def _parse_event_time(candidate: object) -> datetime | None:
    if candidate is None:
        return None
    if not isinstance(candidate, str) or not candidate.strip():
        return None
    try:
        parsed = datetime.fromisoformat(candidate.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def validate_synthesis(
    payload: JsonObject,
    expected_ids: set[int],
    enabled_rule_ids: set[str],
    schema_dir: Path,
    source_links: Mapping[int, str | None] | None = None,
    allowed_priorities: set[str] | None = None,
    rule_priorities: Mapping[str, str] | None = None,
    priority_ranks: Mapping[str, int] | None = None,
) -> AnalysisResult:
    _validate_schema(payload, "synthesis.schema.json", schema_dir)
    summary_contract = _summary_contract(schema_dir / "synthesis.schema.json")
    processed = _integers(payload, "processed_message_ids")
    excluded = _integers(payload, "excluded_message_ids")
    _validate_exact_ids((*processed, *excluded), expected_ids)
    findings = _objects(payload, "findings")
    _validate_known_rules(findings, enabled_rule_ids)
    if allowed_priorities is not None:
        normalized_allowed = {p.casefold() for p in allowed_priorities}
        invalid = sorted(
            {_string(finding, "priority").casefold() for finding in findings} - normalized_allowed
        )
        if invalid:
            _raise(f"unknown priority: {', '.join(invalid)}")
    duplicate_groups = _duplicate_groups(
        _objects(payload, "duplicate_groups"), expected_ids, source_links
    )
    return AnalysisResult(
        findings=tuple(
            _finding(
                item, expected_ids, source_links, rule_priorities, priority_ranks, summary_contract
            )
            for item in findings
        ),
        summary=_string(payload, "overview"),
        duplicate_groups=duplicate_groups,
        processed_message_ids=tuple(processed),
        excluded_message_ids=tuple(excluded),
    )


def _validate_schema(payload: JsonObject, schema_name: str, schema_dir: Path) -> None:
    try:
        schema = json.loads((schema_dir / schema_name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValidationError(f"unable to load analyzer schema: {schema_name}") from error
    errors = sorted(Draft202012Validator(schema).iter_errors(payload), key=str)
    if errors:
        raise ValidationError(str(errors[0])) from errors[0]


def _validate_known_rules(entries: Iterable[JsonObject], enabled_rule_ids: set[str]) -> None:
    values = tuple(entries)
    unknown = sorted(
        rule_id
        for entry in values
        for rule_id in (_optional_string(entry, "rule_id"), *_strings(entry, "matched_rule_ids"))
        if rule_id is not None and rule_id not in enabled_rule_ids
    )
    if unknown:
        _raise(f"unknown rule id: {', '.join(sorted(set(unknown)))}")
    for entry in values:
        rule_ids = _strings(entry, "matched_rule_ids")
        duplicates = sorted({rule_id for rule_id in rule_ids if rule_ids.count(rule_id) > 1})
        if duplicates:
            _raise(f"duplicated rule ids: {', '.join(duplicates)}")


def _validate_supported_evidence(accounts: Iterable[JsonObject]) -> None:
    markers = (
        "no message content",
        "input content unavailable",
        "input content could not be inspected",
        "input and rules files could not be read",
        "no supported matching evidence",
        "workspace read-only sandbox failed",
    )
    if any(
        marker in evidence.casefold()
        for account in accounts
        for evidence in _strings(account, "evidence")
        for marker in markers
    ):
        _raise("unsupported analyzer evidence: analyzer could not inspect input")


def _validate_exact_ids(actual: Iterable[int], expected: set[int]) -> None:
    ids = tuple(actual)
    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    missing, extra = sorted(expected - set(ids)), sorted(set(ids) - expected)
    if duplicates:
        _raise(f"duplicated message ids: {', '.join(map(str, duplicates))}")
    if missing:
        _raise(f"missing message ids: {', '.join(map(str, missing))}")
    if extra:
        _raise(f"unknown message ids: {', '.join(map(str, extra))}")


def _finding(
    value: JsonObject,
    expected_ids: set[int],
    links: Mapping[int, str | None] | None,
    rule_priorities: Mapping[str, str] | None,
    priority_ranks: Mapping[str, int] | None,
    summary_contract: SummaryContract | None,
) -> Finding:
    refs = _source_refs(_objects(value, "source_refs"), expected_ids, links)
    confidence = value["confidence"]
    return Finding(
        _string(value, "rule_id"),
        _highest_matched_rule_priority(
            _strings(value, "matched_rule_ids"), rule_priorities, priority_ranks
        )
        or _string(value, "priority").casefold(),
        (
            summary_contract.compose(_string_mapping(value, "summary_components"))
            if summary_contract is not None
            else _string(value, "summary")
        ),
        _strings(value, "evidence"),
        refs,
        float(cast(int | float, confidence)),
        _strings(value, "matched_rule_ids"),
        _strings(value, "uncertainty"),
        _strings(value, "recommended_actions"),
        _strings(value, "cves"),
        _strings(value, "cvss"),
        _optional_string(value, "exploitation_status"),
        _strings(value, "affected_products"),
        _strings(value, "platforms"),
        _strings(value, "regions"),
        _strings(value, "targets"),
        _strings(value, "malware_or_actor"),
        (
            MappingProxyType(dict(_string_mapping(value, "summary_components")))
            if summary_contract is not None
            else MappingProxyType({})
        ),
    )


def _summary_contract(path: Path) -> SummaryContract | None:
    try:
        declared = "x-mbi-summary" in json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValidationError("unable to load analyzer schema: synthesis.schema.json") from error
    return SummaryContract.from_schema(path) if declared else None


def _highest_matched_rule_priority(
    rule_ids: tuple[str, ...],
    rule_priorities: Mapping[str, str] | None,
    priority_ranks: Mapping[str, int] | None,
    *,
    tags: tuple[str, ...] = (),
) -> str | None:
    if not rule_priorities or not priority_ranks:
        return None
    priorities = [rule_priorities[rule_id].casefold() for rule_id in rule_ids]
    if priorities and "critical" in priority_ranks and any(tag in _CRITICAL_ESCALATION_TAGS for tag in tags):
        priorities.append("critical")
    return max(priorities, key=lambda priority: priority_ranks[priority]) if priorities else None


def _duplicate_groups(
    values: Iterable[JsonObject], expected_ids: set[int], links: Mapping[int, str | None] | None
) -> tuple[DuplicateGroup, ...]:
    groups: list[DuplicateGroup] = []
    used: set[int] = set()
    for value in values:
        canonical, duplicates = (
            _integer(value, "canonical_message_id"),
            _integers(value, "duplicate_message_ids"),
        )
        ids = (canonical, *duplicates)
        _validate_exact_ids(ids, set(ids))
        unknown, overlap = set(ids) - expected_ids, used.intersection(ids)
        if unknown:
            _raise(f"unknown duplicate message ids: {', '.join(map(str, sorted(unknown)))}")
        if overlap:
            _raise(f"overlapping duplicate message ids: {', '.join(map(str, sorted(overlap)))}")
        refs = _source_refs(_objects(value, "source_refs"), expected_ids, links)
        if {ref.message_id for ref in refs} != set(ids):
            _raise("duplicate group source refs must cover canonical and duplicate message ids")
        used.update(ids)
        groups.append(DuplicateGroup(canonical, tuple(duplicates), refs))
    return tuple(groups)


def _source_refs(
    values: Iterable[JsonObject], expected_ids: set[int], links: Mapping[int, str | None] | None
) -> tuple[SourceReference, ...]:
    refs = tuple(
        SourceReference(_integer(value, "message_id"), _optional_string(value, "link"))
        for value in values
    )
    _validate_exact_ids((ref.message_id for ref in refs), {ref.message_id for ref in refs})
    for ref in refs:
        if ref.message_id not in expected_ids:
            _raise(f"unknown source message id: {ref.message_id}")
        if links is not None:
            if ref.message_id not in links:
                _raise(f"missing source link metadata for message {ref.message_id}")
            if ref.link != links[ref.message_id]:
                _raise(f"source link does not match message {ref.message_id}")
    return refs


def _object(value: JsonObject, key: str) -> JsonObject:
    candidate = value[key]
    if not isinstance(candidate, Mapping):
        raise ValidationError(f"{key} must be an object")
    return cast(JsonObject, candidate)


def _objects(value: JsonObject, key: str) -> tuple[JsonObject, ...]:
    candidate = value[key]
    if not isinstance(candidate, list) or not all(isinstance(item, Mapping) for item in candidate):
        raise ValidationError(f"{key} must be an array of objects")
    return tuple(cast(JsonObject, item) for item in candidate)


def _string_mapping(value: JsonObject, key: str) -> Mapping[str, str]:
    candidate = _object(value, key)
    if not all(isinstance(item_key, str) and isinstance(item, str) for item_key, item in candidate.items()):
        raise ValidationError(f"{key} must be an object of strings")
    return cast(Mapping[str, str], candidate)


def _string(value: JsonObject, key: str) -> str:
    candidate = value[key]
    if not isinstance(candidate, str):
        raise ValidationError(f"{key} must be a string")
    return candidate


def _optional_string(value: JsonObject, key: str) -> str | None:
    candidate = value.get(key)
    if candidate is not None and not isinstance(candidate, str):
        raise ValidationError(f"{key} must be a string or null")
    return candidate


def _strings(value: JsonObject, key: str) -> tuple[str, ...]:
    candidate = value[key]
    if not isinstance(candidate, list) or not all(isinstance(item, str) for item in candidate):
        raise ValidationError(f"{key} must be an array of strings")
    return tuple(candidate)


def _integer(value: JsonObject, key: str) -> int:
    candidate = value[key]
    if isinstance(candidate, bool) or not isinstance(candidate, int):
        raise ValidationError(f"{key} must be an integer")
    return candidate


def _integers(value: JsonObject, key: str) -> tuple[int, ...]:
    candidate = value[key]
    if not isinstance(candidate, list) or any(
        isinstance(item, bool) or not isinstance(item, int) for item in candidate
    ):
        raise ValidationError(f"{key} must be an array of integers")
    return tuple(cast(list[int], candidate))


def _json(value: JsonObject) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _raise(message: str) -> NoReturn:
    raise ValidationError(message)
