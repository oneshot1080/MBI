from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest

from mti_digest.configuration.models import IncidentPolicyConfig
from mti_digest.domain.incidents import (
    AuthorityClassification,
    DeliveryOutboxItem,
    Incident,
    IncidentCounts,
    IncidentDecision,
    IncidentDecisionKind,
    IncidentMutationPlan,
    IncidentRevision,
    Observation,
    ObservationFact,
    ObservationFeatures,
)


def test_observation_features_are_provider_neutral_and_immutable() -> None:
    fact = ObservationFact("exfiltration", "200 GB", "confirmed", ("message:42",))
    features = ObservationFeatures(
        message_id=42,
        event_type="breach",
        identifiers=(),
        actors=("xyz",),
        malware=(),
        victims=("acme",),
        vendors_products=(),
        event_time=datetime(2026, 8, 25, tzinfo=UTC),
        facts=(fact,),
        impact=("exfiltration",),
        exploitation=("active_exploitation",),
        source_role="news",
        confidence=0.92,
    )

    assert features.impact == ("exfiltration",)
    assert features.exploitation == ("active_exploitation",)
    assert not hasattr(features, "__dict__")
    with pytest.raises(FrozenInstanceError):
        features.confidence = 0.1  # type: ignore[misc]


def test_authority_classification_is_provider_neutral_frozen_and_slotted() -> None:
    classification = AuthorityClassification(
        source_role="government",
        is_authoritative=True,
        reason_codes=("configured_authority",),
    )

    assert classification.source_role == "government"
    assert classification.is_authoritative is True
    assert classification.reason_codes == ("configured_authority",)
    assert not hasattr(classification, "__dict__")
    with pytest.raises(FrozenInstanceError):
        classification.is_authoritative = False  # type: ignore[misc]


def test_incident_decision_kind_has_only_the_approved_values() -> None:
    assert get_args(IncidentDecisionKind) == (
        "new_incident",
        "material_update",
        "duplicate_observation",
        "authoritative_confirmation",
        "uncertain",
    )


def test_incident_domain_contracts_preserve_key_fields_and_defaults() -> None:
    observed_at = datetime(2026, 8, 25, tzinfo=UTC)
    fact = ObservationFact("kev", "CVE-2026-0042", "confirmed", ("message:42",))
    features = ObservationFeatures(
        42,
        "vulnerability",
        ("CVE-2026-0042",),
        (),
        (),
        (),
        ("acme/widget",),
        observed_at,
        (fact,),
        (),
        ("kev",),
        "government",
        1.0,
    )
    observation = Observation(42, "https://example.test/42", "sha256:42", features)
    incident = Incident(
        "incident-42", "vulnerability", observed_at, observed_at, features.identifiers, (fact,)
    )
    revision = IncidentRevision("revision-42", incident.incident_id, observed_at, 42, (fact,))
    decision = IncidentDecision(
        "material_update", incident.incident_id, (), ("new_kev",), 1.0, (fact,)
    )
    mutation = IncidentMutationPlan(observation, decision, incident, revision)
    outbox = DeliveryOutboxItem("delivery-42", "run-42", Path("report.md"), "summary")

    assert mutation.revision == revision
    assert IncidentCounts() == IncidentCounts(0, 0, 0, 0, 0, 0, 0, 0)
    assert outbox.status == "pending"
    assert outbox.summary_message_id is None
    assert outbox.document_message_id is None
    assert outbox.last_error is None


def test_all_incident_contracts_are_frozen_and_slotted() -> None:
    observed_at = datetime(2026, 8, 25, tzinfo=UTC)
    fact = ObservationFact("kev", "CVE-2026-0042", "confirmed", ("message:42",))
    features = ObservationFeatures(
        42,
        "vulnerability",
        ("CVE-2026-0042",),
        (),
        (),
        (),
        ("acme/widget",),
        observed_at,
        (fact,),
        (),
        ("kev",),
        "government",
        1.0,
    )
    authority = AuthorityClassification("government", True, ("configured_authority",))
    observation = Observation(42, "https://example.test/42", "sha256:42", features)
    incident = Incident(
        "incident-42", "vulnerability", observed_at, observed_at, features.identifiers, (fact,)
    )
    revision = IncidentRevision("revision-42", incident.incident_id, observed_at, 42, (fact,))
    decision = IncidentDecision(
        "material_update", incident.incident_id, (), ("new_kev",), 1.0, (fact,)
    )
    mutation = IncidentMutationPlan(observation, decision, incident, revision)
    counts = IncidentCounts()
    outbox = DeliveryOutboxItem("delivery-42", "run-42", Path("report.md"), "summary")
    policy = IncidentPolicyConfig.defaults()
    values_and_assignments = (
        (fact, "value", "changed"),
        (features, "confidence", 0.5),
        (authority, "is_authoritative", False),
        (observation, "content_hash", "changed"),
        (incident, "event_type", "changed"),
        (revision, "source_message_id", 7),
        (decision, "identity_confidence", 0.5),
        (mutation, "revision", None),
        (counts, "input_messages", 1),
        (outbox, "status", "sent"),
        (policy, "mode", "enforce"),
    )

    for value, field, replacement in values_and_assignments:
        assert not hasattr(value, "__dict__")
        with pytest.raises(FrozenInstanceError):
            setattr(value, field, replacement)


def test_incident_policy_uses_all_approved_defaults() -> None:
    policy = IncidentPolicyConfig.defaults()

    assert policy.mode == "shadow"
    assert policy.identity_threshold == 0.95
    assert policy.duplicate_threshold == 0.98
    assert policy.attack_ttl_days == 90
    assert policy.campaign_ttl_days == 180
    assert policy.generic_ttl_days == 30
    assert policy.stable_identifier_ttl_days is None
    assert policy.authoritative_sources == ("cisa.gov", "cert.gov.vn")
    assert policy.material_fact_types == (
        "public_poc",
        "kev",
        "active_exploitation",
        "patch_workaround",
        "new_victim_product",
        "exfiltration_leak",
        "scope_impact",
        "attribution_ioc_ttp",
        "recovery_status",
        "authoritative_confirmation",
    )
    assert policy.entity_aliases == {}
    with pytest.raises(TypeError):
        policy.entity_aliases["lockbit 3.0"] = "lockbit"  # type: ignore[index]


def test_incident_policy_defensively_freezes_constructor_aliases() -> None:
    aliases = {"lockbit 3.0": "lockbit"}
    policy = replace(IncidentPolicyConfig.defaults(), entity_aliases=aliases)

    aliases["lockbit 3.0"] = "changed"

    assert policy.entity_aliases == {"lockbit 3.0": "lockbit"}
    with pytest.raises(TypeError):
        policy.entity_aliases["new"] = "alias"  # type: ignore[index]
