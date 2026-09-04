"""Deterministic incident resolver decisions (Task 6, TDD RED first)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from mti_digest.application.incidents import IncidentResolver
from mti_digest.configuration.models import IncidentPolicyConfig
from mti_digest.domain.incidents import (
    Incident,
    IncidentMutationPlan,
    ObservationFact,
    ObservationFeatures,
)

OBSERVED_AT = datetime(2026, 8, 25, tzinfo=UTC)


def _policy() -> IncidentPolicyConfig:
    return IncidentPolicyConfig.defaults()


def _features(
    message_id: int = 42,
    event_type: str = "breach",
    identifiers: tuple[str, ...] = (),
    actors: tuple[str, ...] = (),
    malware: tuple[str, ...] = (),
    victims: tuple[str, ...] = (),
    facts: tuple[ObservationFact, ...] = (),
    source_role: str = "news",
) -> ObservationFeatures:
    return ObservationFeatures(
        message_id=message_id,
        event_type=event_type,
        identifiers=identifiers,
        actors=actors,
        malware=malware,
        victims=victims,
        vendors_products=(),
        event_time=datetime(2026, 8, 25, tzinfo=UTC),
        facts=facts,
        impact=(),
        exploitation=(),
        source_role=source_role,
        confidence=0.92,
    )


def _incident(
    incident_id: str = "inc-001",
    event_type: str = "breach",
    last_seen_at: datetime = OBSERVED_AT,
    identity_keys: tuple[str, ...] = ("CVE-2026-0001",),
    current_facts: tuple[ObservationFact, ...] = (),
) -> Incident:
    first_seen_at = last_seen_at - timedelta(days=1)
    return Incident(
        incident_id=incident_id,
        event_type=event_type,
        first_seen_at=first_seen_at,
        last_seen_at=last_seen_at,
        identity_keys=identity_keys,
        current_facts=current_facts,
    )


def _background_fact() -> ObservationFact:
    return ObservationFact(
        type="scope_impact",
        value="initial scope",
        claim_status="confirmed",
        evidence=("message:40",),
    )


def _exfiltration_fact() -> ObservationFact:
    return ObservationFact(
        type="exfiltration_leak",
        value="200 GB exfiltrated",
        claim_status="confirmed",
        evidence=("message:42",),
    )


def _resolve_fixture(scenario: str) -> IncidentMutationPlan:
    policy = _policy()
    resolver = IncidentResolver(policy)
    if scenario == "no_candidate":
        features = _features(message_id=1, identifiers=("CVE-2026-0001",))
        return resolver.resolve(features, (), OBSERVED_AT)
    if scenario == "same_identity_no_delta":
        fact = _background_fact()
        features = _features(
            message_id=42,
            identifiers=("cve-2026-0001",),
            facts=(fact,),
        )
        candidate = _incident(
            incident_id="inc-001",
            identity_keys=("CVE-2026-0001",),
            current_facts=(fact,),
        )
        return resolver.resolve(features, (candidate,), OBSERVED_AT)
    if scenario == "same_identity_new_exfiltration":
        background = _background_fact()
        exfiltration = _exfiltration_fact()
        features = _features(
            message_id=43,
            identifiers=("CVE-2026-0001",),
            facts=(background, exfiltration),
        )
        candidate = _incident(
            incident_id="inc-001",
            identity_keys=("CVE-2026-0001",),
            current_facts=(background,),
        )
        return resolver.resolve(features, (candidate,), OBSERVED_AT)
    if scenario == "official_confirmation_no_delta":
        fact = _background_fact()
        features = _features(
            message_id=44,
            identifiers=("CVE-2026-0001",),
            facts=(fact,),
            source_role="cisa.gov",
        )
        candidate = _incident(
            incident_id="inc-001",
            identity_keys=("CVE-2026-0001",),
            current_facts=(fact,),
        )
        return resolver.resolve(features, (candidate,), OBSERVED_AT)
    if scenario == "multiple_candidates":
        fact = _background_fact()
        features = _features(
            message_id=45,
            identifiers=("CVE-2026-0001",),
            facts=(fact,),
        )
        first = _incident(
            incident_id="inc-001",
            identity_keys=("CVE-2026-0001",),
            current_facts=(fact,),
        )
        second = _incident(
            incident_id="inc-002",
            identity_keys=("CVE-2026-0001",),
            current_facts=(fact,),
        )
        return resolver.resolve(features, (first, second), OBSERVED_AT)
    if scenario == "same_actor_victim_after_attack_ttl":
        old = OBSERVED_AT - timedelta(days=100)
        features = _features(
            message_id=46,
            event_type="breach",
            actors=("LockBit",),
            victims=("Acme Corp",),
        )
        candidate = _incident(
            incident_id="inc-009",
            event_type="breach",
            last_seen_at=old,
            identity_keys=("LockBit", "Acme Corp"),
        )
        return resolver.resolve(features, (candidate,), OBSERVED_AT)
    raise AssertionError(f"unknown scenario {scenario!r}")


def test_resolver_decisions_are_deterministic_no_candidate() -> None:
    assert _resolve_fixture("no_candidate").decision.kind == "new_incident"


def test_resolver_decisions_are_deterministic_same_identity_no_delta() -> None:
    assert _resolve_fixture("same_identity_no_delta").decision.kind == "duplicate_observation"


def test_resolver_decisions_are_deterministic_same_identity_new_exfiltration() -> None:
    assert _resolve_fixture("same_identity_new_exfiltration").decision.kind == "material_update"


def test_resolver_decisions_are_deterministic_official_confirmation_no_delta() -> None:
    plan = _resolve_fixture("official_confirmation_no_delta")
    assert plan.decision.kind == "authoritative_confirmation"


def test_resolver_decisions_are_deterministic_multiple_candidates() -> None:
    assert _resolve_fixture("multiple_candidates").decision.kind == "uncertain"


def test_resolver_decisions_are_deterministic_same_actor_victim_after_attack_ttl() -> None:
    plan = _resolve_fixture("same_actor_victim_after_attack_ttl")
    assert plan.decision.kind == "new_incident"


def test_resolve_is_byte_for_byte_deterministic() -> None:
    first = _resolve_fixture("same_identity_new_exfiltration")
    second = _resolve_fixture("same_identity_new_exfiltration")
    assert first == second
    assert repr(first) == repr(second)


def test_candidate_order_does_not_change_decision() -> None:
    fact = _background_fact()
    features = _features(
        message_id=45,
        identifiers=("CVE-2026-0001",),
        facts=(fact,),
    )
    first = _incident(incident_id="inc-001", identity_keys=("CVE-2026-0001",))
    second = _incident(incident_id="inc-002", identity_keys=("CVE-2026-0001",))
    resolver = IncidentResolver(_policy())
    forward = resolver.resolve(features, (first, second), OBSERVED_AT)
    backward = resolver.resolve(features, (second, first), OBSERVED_AT)
    assert forward.decision.kind == "uncertain"
    assert forward == backward


def test_unknown_fact_type_fails_open_to_uncertain() -> None:
    background = _background_fact()
    strange = ObservationFact(
        type="alien_telemetry",
        value="something novel",
        claim_status="confirmed",
        evidence=("message:47",),
    )
    features = _features(
        message_id=47,
        identifiers=("CVE-2026-0001",),
        facts=(background, strange),
    )
    candidate = _incident(
        incident_id="inc-001",
        identity_keys=("CVE-2026-0001",),
        current_facts=(background,),
    )
    plan = IncidentResolver(_policy()).resolve(features, (candidate,), OBSERVED_AT)
    assert plan.decision.kind == "uncertain"
