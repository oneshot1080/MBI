import json
from pathlib import Path

import pytest

from mbi.domain.incidents import ObservationFact


def test_typed_identity_normalizes_cve_and_keeps_entity_type():
    from mbi.domain.incident_quality import typed_identities

    values = typed_identities(
        {"identifiers": [" cve-2026-1234 "], "actors": [" Acme  Group "], "malware": ["Acme Group"]}
    )
    assert {tuple(i.values()) for i in values} == {
        ("cve", "CVE-2026-1234"),
        ("actor", "acme group"),
        ("malware", "acme group"),
    }


def test_fact_supersession_preserves_old_evidence():
    from mbi.domain.incident_quality import fact_history

    old = ObservationFact("impact", "10 users", "claimed", ("source1",), fact_id="old")
    new = ObservationFact(
        "impact", "20 users", "confirmed", ("source2",), fact_id="new", supersedes="old"
    )
    result = fact_history((old, new))
    assert result[0]["status"] == "superseded"
    assert result[0]["evidence"] == ["source1"]
    assert result[1]["status"] == "current"
    with pytest.raises(ValueError, match="reference"):
        fact_history(
            (ObservationFact("impact", "x", "claimed", (), fact_id="x", supersedes="missing"),)
        )


def test_policy_warning_does_not_reject_existing_policy():
    from mbi.domain.incident_quality import rule_warnings

    rules = [
        {
            "id": "r",
            "enabled": True,
            "dedup": {
                "enabled": True,
                "identity_fields": ["actor"],
                "material_fact_types": [],
                "ttl_hours": "unlimited",
            },
        }
    ]
    result = rule_warnings(rules)
    assert {i["code"] for i in result} == {
        "empty_material_types",
        "broad_identity",
        "unlimited_identity",
    }
    assert rule_warnings([{**rules[0], "dedup": {"enabled": False}}]) == []


def test_same_entity_requires_event_evidence_in_shadow():
    from mbi.domain.incident_quality import shadow_identity

    assert (
        shadow_identity(
            {"identifiers": ["CVE-2026-1234"]},
            [{"incident_id": "a", "identity_keys": ["CVE-2026-1234"], "current_facts": []}],
        )["decision"]
        == "uncertain"
    )
    candidates = [
        {
            "incident_id": "a",
            "identity_keys": ["CVE-2026-1234"],
            "current_facts": [{"type": "event_id", "value": "campaign-a"}],
        }
    ]
    result = shadow_identity(
        {"identifiers": ["CVE-2026-1234"], "identity_by_rule": {"r": {"event_id": "campaign-a"}}},
        candidates,
    )
    assert result["decision"] == "same_incident"
    assert result["candidate_ids"] == ["a"]


def test_fact_annotations_survive_analyzer_boundary():
    from mbi.application.stages import _observation_fact

    value = {
        "type": "impact",
        "value": "20",
        "claim_status": "confirmed",
        "evidence": ["source"],
        "fact_id": "new",
        "supersedes": "old",
    }
    fact = _observation_fact(value)
    assert fact.fact_id == "new"
    assert fact.supersedes == "old"


@pytest.mark.parametrize(
    "sample",
    json.loads((Path(__file__).parents[1] / "fixtures/incident-shadow-labels.json").read_text()),
    ids=lambda sample: sample["name"],
)
def test_shadow_synthetic_labels(sample):
    from mbi.domain.incident_quality import shadow_identity

    assert (
        shadow_identity(sample["features"], sample["candidates"])["decision"] == sample["expected"]
    )


def test_shadow_identity_accepts_dataclass_candidates_and_rejects_junk():
    from mbi.domain.incident_quality import shadow_identity
    from mbi.domain.incidents import Incident, ObservationFeatures

    observed_at = __import__("datetime").datetime(2026, 7, 20, tzinfo=__import__("datetime").UTC)
    features = ObservationFeatures(
        message_id=1,
        identifiers=("CVE-2026-1234",),
        actors=(),
        malware=(),
        victims=(),
        vendors_products=(),
        event_time=None,
        facts=(),
        impact=(),
        exploitation=(),
        source_role="news",
        confidence=0.9,
        identity_by_rule={"r": {"event_id": "campaign-a"}},
    )
    incident = Incident(
        "a",
        observed_at,
        observed_at,
        ("CVE-2026-1234",),
        (ObservationFact("event_id", "campaign-a", "confirmed", ("m1",)),),
    )

    result = shadow_identity(features, (incident, object()))

    assert result["mode"] == "shadow"
    assert result["candidate_ids"] == ["a"]
    assert result["typed_identities"][0] == {"type": "cve", "value": "CVE-2026-1234"}

    with pytest.raises(TypeError, match="unsupported features"):
        shadow_identity(object(), ())
