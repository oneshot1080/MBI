"""Deterministic incident resolver decisions (Task 6, TDD RED first)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from mbi.application.incidents import IncidentResolver
from mbi.application.run_digest import RunDigest
from mbi.configuration.models import DedupPolicy, IncidentPolicyConfig
from mbi.domain.incidents import (
    Incident,
    IncidentMutationPlan,
    ObservationFact,
    ObservationFeatures,
)

OBSERVED_AT = datetime(2026, 8, 25, tzinfo=UTC)


def _policy() -> IncidentPolicyConfig:
    return IncidentPolicyConfig.defaults()


def _resolver() -> IncidentResolver:
    return IncidentResolver(
        _policy(),
        {"default": DedupPolicy(True, "unlimited", ("identifiers",), ("scope_impact", "exfiltration_leak"), ("cisa.gov",))},
    )


def _features(
    message_id: int = 42,
    identifiers: tuple[str, ...] = (),
    actors: tuple[str, ...] = (),
    malware: tuple[str, ...] = (),
    victims: tuple[str, ...] = (),
    vendors_products: tuple[str, ...] = (),
    facts: tuple[ObservationFact, ...] = (),
    source_role: str = "news",
) -> ObservationFeatures:
    return ObservationFeatures(
        message_id=message_id,
        identifiers=identifiers,
        actors=actors,
        malware=malware,
        victims=victims,
        vendors_products=vendors_products,
        event_time=datetime(2026, 8, 25, tzinfo=UTC),
        facts=facts,
        impact=(),
        exploitation=(),
        source_role=source_role,
        confidence=0.92,
        matched_rule_ids=("default",),
        priority="high",
        identity_by_rule={"default": {
            field: values[0] for field, values in {
                "identifiers": identifiers, "actors": actors, "victims": victims, "malware": malware,
            }.items() if values
        }},
    )


def _incident(
    incident_id: str = "inc-001",
    last_seen_at: datetime = OBSERVED_AT,
    identity_keys: tuple[str, ...] = ("CVE-2026-0001",),
    current_facts: tuple[ObservationFact, ...] = (),
) -> Incident:
    first_seen_at = last_seen_at - timedelta(days=1)
    return Incident(
        incident_id=incident_id,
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
    resolver = _resolver()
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
        return resolver.resolve(features, (candidate,), OBSERVED_AT, "https://cisa.gov/advisory")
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
            actors=("LockBit",),
            victims=("Acme Corp",),
        )
        candidate = _incident(
            incident_id="inc-009",
            last_seen_at=old,
            identity_keys=("LockBit", "Acme Corp"),
        )
        return IncidentResolver(
            policy,
            {"default": DedupPolicy(True, 24, ("actors", "victims"), (), ())},
            "rules",
        ).resolve(features, (candidate,), OBSERVED_AT)
    raise AssertionError(f"unknown scenario {scenario!r}")


def test_resolver_decisions_are_deterministic_no_candidate() -> None:
    assert _resolve_fixture("no_candidate").decision.kind == "new_incident"


def test_resolve_rules_creates_one_incident_for_multiple_matched_rules() -> None:
    features = _features(77, identifiers=("CVE-2026-0077",))
    features = replace(features, matched_rule_ids=("default", "second"), identity_by_rule={
        "default": {"identifiers": "CVE-2026-0077"},
        "second": {"identifiers": "CVE-2026-0077"},
    })
    resolver = IncidentResolver(_policy(), {
        "default": DedupPolicy(True, "unlimited", ("identifiers",), (), ()),
        "second": DedupPolicy(True, "unlimited", ("identifiers",), (), ()),
    }, "rules")
    plans = resolver.resolve_rules(features, {"default": (), "second": ()}, OBSERVED_AT)

    assert len(plans) == 1
    assert plans[0].incident is not None
    assert tuple(item.rule_id for item in plans[0].rule_decisions) == ("default", "second")
    assert {item.incident_id for item in plans[0].rule_decisions} == {plans[0].incident.incident_id}


def test_exclusive_focus_rule_owns_one_incident_but_keeps_all_matches() -> None:
    features = replace(_features(78, identifiers=("CVE-2026-0078",)), matched_rule_ids=("default", "focus"), identity_by_rule={
        "default": {"identifiers": "CVE-2026-0078"},
        "focus": {"identifiers": "CVE-2026-0078"},
    })
    resolver = IncidentResolver(
        _policy(),
        {
            "default": DedupPolicy(True, "unlimited", ("identifiers",), (), ()),
            "focus": DedupPolicy(True, "unlimited", ("identifiers",), (), ()),
        },
        "rules",
        exclusive_rules=frozenset({"focus"}),
    )

    plans = resolver.resolve_rules(features, {"default": (), "focus": ()}, OBSERVED_AT)

    assert len(plans) == 1
    assert plans[0].incident is not None
    assert tuple(item.rule_id for item in plans[0].rule_decisions) == ("default", "focus")
    assert {item.incident_id for item in plans[0].rule_decisions} == {plans[0].incident.incident_id}


def test_aggregate_prefers_matched_duplicate_over_uncertain_rule() -> None:
    duplicate = _resolver().resolve(_features(80, identifiers=("CVE-2026-0080",)), (_incident("inc-80", identity_keys=("CVE-2026-0080",)),), OBSERVED_AT)
    uncertain = replace(duplicate, decision=replace(duplicate.decision, kind="uncertain", incident_id=None))
    combined = RunDigest._combine_rule_plans((duplicate, uncertain))
    assert combined.decision.kind == "duplicate_observation"
    assert combined.decision.incident_id == "inc-80"


def test_ttl_rejects_observation_before_episode_start() -> None:
    future = _incident(last_seen_at=OBSERVED_AT + timedelta(days=2))
    plan = IncidentResolver(_policy(), {"default": DedupPolicy(True, 24, ("identifiers",), (), ())}).resolve(
        _features(81, identifiers=("CVE-2026-0081",)), (replace(future, first_seen_at=OBSERVED_AT + timedelta(days=1), identity_keys=("CVE-2026-0081",)),), OBSERVED_AT
    )
    assert plan.decision.kind == "new_incident"
    assert "ttl_expired" in plan.decision.reason_codes


def test_authority_role_without_verified_source_url_does_not_confirm() -> None:
    candidate = _incident(identity_keys=("CVE-2026-0082",), current_facts=(_background_fact(),))
    features = _features(82, identifiers=("CVE-2026-0082",), facts=(_background_fact(),), source_role="official")
    plan = _resolver().resolve(features, (candidate,), OBSERVED_AT)
    assert plan.decision.kind == "duplicate_observation"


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
    resolver = _resolver()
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
    plan = _resolver().resolve(features, (candidate,), OBSERVED_AT)
    assert plan.decision.kind == "uncertain"


def test_multi_candidate_resolves_to_strictly_higher_confidence() -> None:
    fact = _background_fact()
    features = _features(
        message_id=48,
        identifiers=("CVE-2026-0001",),
        actors=("APT29",),
        facts=(fact,),
    )
    exact_candidate = _incident(
        incident_id="inc-exact",
        identity_keys=("CVE-2026-0001",),
        current_facts=(fact,),
    )
    actor_only_candidate = _incident(
        incident_id="inc-actor",
        identity_keys=("APT29",),
        current_facts=(fact,),
    )
    plan = _resolver().resolve(features, (exact_candidate, actor_only_candidate), OBSERVED_AT)
    assert plan.decision.kind == "duplicate_observation"
    assert plan.decision.incident_id == "inc-exact"


def test_empty_allowlist_does_not_fail_to_uncertain() -> None:
    fact = _background_fact()
    features = _features(
        message_id=49,
        identifiers=("CVE-2026-0001",),
        facts=(fact,),
    )
    candidate = _incident(
        incident_id="inc-001",
        identity_keys=("CVE-2026-0001",),
        current_facts=(),
    )
    # Dedup enabled but material_fact_types is empty tuple ()
    resolver = IncidentResolver(
        _policy(),
        {"default": DedupPolicy(True, "unlimited", ("identifiers",), (), ())},
    )
    plan = resolver.resolve(features, (candidate,), OBSERVED_AT)
    assert plan.decision.kind == "duplicate_observation"
    assert plan.decision.incident_id == "inc-001"


def test_combine_rule_plans_prioritizes_material_update_over_new_incident() -> None:
    fact = _exfiltration_fact()
    candidate = _incident("inc-001")
    features = _features(50, identifiers=("CVE-2026-0001",), facts=(fact,))
    resolver = _resolver()
    update_plan = resolver.resolve(features, (candidate,), OBSERVED_AT)
    new_plan = resolver.resolve(features, (), OBSERVED_AT)
    assert update_plan.decision.kind == "material_update"
    assert new_plan.decision.kind == "new_incident"

    combined = RunDigest._combine_rule_plans((update_plan, new_plan))
    assert combined.decision.kind == "material_update"
    assert combined.decision.incident_id == "inc-001"


def test_resolve_with_empty_matched_rule_ids_creates_new_incident() -> None:
    features = replace(
        _features(51, malware=("MovieReaper",)),
        matched_rule_ids=(),
        identity_by_rule={},
    )
    resolver = _resolver()
    plan = resolver.resolve(features, (), OBSERVED_AT)
    assert plan.decision.kind == "new_incident"
    assert plan.decision.incident_id == "inc-000051"


def test_pre_cve_vulnerability_falls_back_to_vendors_products() -> None:
    features = replace(
        _features(52, vendors_products=("Next.js", "ImageResponse")),
        matched_rule_ids=("rce-lpe-vulnerability",),
        identifiers=(),
        identity_by_rule={},
    )
    resolver = IncidentResolver(
        _policy(),
        {"rce-lpe-vulnerability": DedupPolicy(True, 72, ("identifiers",), (), ())},
        "rules",
    )
    plan = resolver.resolve(features, (), OBSERVED_AT)
    assert plan.decision.kind == "new_incident"
    assert plan.decision.incident_id == "inc-000052"
    assert "Next.js" in plan.incident.identity_keys
    # When official identifier is not available, record as "Chưa rõ" in rule identity mapping,
    # but never leak "Chưa rõ" into candidate identity keys.
    assert plan.observation.features.identity_by_rule["rce-lpe-vulnerability"]["identifiers"] == "Chưa rõ"
    assert "Chưa rõ" not in plan.incident.identity_keys


def test_ghsa_identifier_is_stable_and_resolves() -> None:
    features = replace(
        _features(53, identifiers=("GHSA-c968-33g3-wh7p",)),
        matched_rule_ids=("software-supply-chain",),
        identity_by_rule={},
    )
    resolver = IncidentResolver(
        _policy(),
        {"software-supply-chain": DedupPolicy(True, "unlimited", ("identifiers",), (), ())},
        "rules",
    )
    plan = resolver.resolve(features, (), OBSERVED_AT)
    assert plan.decision.kind == "new_incident"
    assert "GHSA-c968-33g3-wh7p" in plan.incident.identity_keys


def test_populate_rule_identities_backfills_before_candidates() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "software-supply-chain": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("scope_impact",), ()
            ),
            "new-malware-analysis": DedupPolicy(
                True, "unlimited", ("malware",), ("scope_impact",), ()
            ),
        },
        "rules",
    )
    features = replace(
        _features(54, malware=("OPTIMJACK",), vendors_products=("Optimizely; Web Experimentation",)),
        matched_rule_ids=("software-supply-chain", "new-malware-analysis"),
        identifiers=(),
        identity_by_rule={},
    )
    populated = resolver.populate_rule_identities(features)
    assert populated.identity_by_rule["software-supply-chain"] == {
        "vendors_products": "Optimizely; Web Experimentation",
        "identifiers": "Chưa rõ",
    }
    assert populated.identity_by_rule["new-malware-analysis"] == {
        "malware": "OPTIMJACK",
    }


def test_optimizely_vendor_product_variations_and_cross_field_malware_merge() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "software-supply-chain": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("scope_impact", "exfiltration_leak"), ()
            ),
            "new-malware-analysis": DedupPolicy(
                True, "unlimited", ("malware",), ("scope_impact", "exfiltration_leak"), ()
            ),
        },
        "rules",
    )
    existing = _incident(
        incident_id="inc-072529",
        identity_keys=("Optimizely; Optimizely", "OPTIMJACK"),
        current_facts=(_background_fact(),),
    )

    for idx, vp in enumerate(
        (
            "Optimizely; Optimizely",
            "Optimizely; Web Experimentation",
            "Optimizely; Project JavaScript",
            "Optimizely; Optimizely Web Experimentation",
        ),
        start=60,
    ):
        features = replace(
            _features(idx, vendors_products=(vp,), facts=(_exfiltration_fact(),)),
            matched_rule_ids=("software-supply-chain",),
            identifiers=(),
            identity_by_rule={"software-supply-chain": {"vendors_products": vp, "identifiers": "Chưa rõ"}},
        )
        plan = resolver.resolve(features, (existing,), OBSERVED_AT)
        assert plan.decision.kind == "material_update"
        assert plan.decision.incident_id == "inc-072529"
        assert plan.decision.identity_confidence >= 0.98

    cross_field_features = replace(
        _features(65, malware=("OPTIMJACK",), vendors_products=("Optimizely; Web Experimentation",), facts=(_exfiltration_fact(),)),
        matched_rule_ids=("software-supply-chain",),
        identifiers=(),
        identity_by_rule={"software-supply-chain": {"identifiers": "OPTIMJACK", "vendors_products": "Optimizely; Web Experimentation"}},
    )
    cross_plan = resolver.resolve(cross_field_features, (existing,), OBSERVED_AT)
    assert cross_plan.decision.kind == "material_update"
    assert cross_plan.decision.incident_id == "inc-072529"
    assert cross_plan.decision.identity_confidence >= 0.98


def test_umbrella_vendor_different_products_do_not_merge() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "popular-products": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("scope_impact", "exfiltration_leak"), ()
            ),
        },
        "rules",
    )
    existing = _incident(
        incident_id="inc-ms-paint",
        identity_keys=("Microsoft; Windows Paint",),
        current_facts=(_background_fact(),),
    )
    features = replace(
        _features(70, vendors_products=("Microsoft; Exchange Server",), facts=(_exfiltration_fact(),)),
        matched_rule_ids=("popular-products",),
        identifiers=(),
        identity_by_rule={"popular-products": {"vendors_products": "Microsoft; Exchange Server", "identifiers": "Chưa rõ"}},
    )
    plan = resolver.resolve(features, (existing,), OBSERVED_AT)
    assert plan.decision.kind == "new_incident"


def test_material_update_accumulates_specific_identity_keys() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "software-supply-chain": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("scope_impact", "exfiltration_leak"), ()
            ),
        },
        "rules",
    )
    existing = _incident(
        incident_id="inc-072529",
        identity_keys=("Optimizely; Optimizely",),
        current_facts=(_background_fact(),),
    )
    features = replace(
        _features(
            75,
            identifiers=("Chưa rõ",),
            malware=("cryptocurrency clippers", "OPTIMJACK"),
            vendors_products=("Optimizely; Web Experimentation",),
            facts=(_exfiltration_fact(),),
        ),
        matched_rule_ids=("software-supply-chain",),
        identity_by_rule={"software-supply-chain": {"vendors_products": "Optimizely; Web Experimentation", "identifiers": "Chưa rõ"}},
    )
    plan = resolver.resolve(features, (existing,), OBSERVED_AT)
    assert plan.decision.kind == "material_update"
    assert plan.incident is not None
    assert "Optimizely; Optimizely" in plan.incident.identity_keys
    assert "OPTIMJACK" in plan.incident.identity_keys
    assert "Optimizely; Web Experimentation" in plan.incident.identity_keys
    assert "cryptocurrency clippers" not in plan.incident.identity_keys
    assert "Chưa rõ" not in plan.incident.identity_keys


def test_narrative_facts_resolve_to_duplicate_and_outrank_secondary_new_incident() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "software-supply-chain": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("cve", "affected_product", "exploitation"), ()
            ),
            "popular-products": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("cve", "affected_product", "exploitation"), ()
            ),
        },
        "rules",
    )
    existing = _incident(
        incident_id="inc-072529",
        identity_keys=("Optimizely; Optimizely", "OPTIMJACK"),
        current_facts=(
            ObservationFact(type="affected_product", value="Optimizely", claim_status="confirmed", evidence=("m1",)),
        ),
    )

    narrative_facts = (
        ObservationFact(type="attack_vector", value="Malicious JS injection", claim_status="confirmed", evidence=("m2",)),
        ObservationFact(type="remediation", value="Rotate Optimizely keys", claim_status="confirmed", evidence=("m2",)),
        ObservationFact(type="campaign", value="OPTIMJACK clipper", claim_status="confirmed", evidence=("m2",)),
    )
    features = replace(
        _features(80, malware=("OPTIMJACK",), vendors_products=("Optimizely; Web Experimentation",), facts=narrative_facts),
        matched_rule_ids=("software-supply-chain", "popular-products"),
        identifiers=(),
        identity_by_rule={
            "software-supply-chain": {"vendors_products": "Optimizely; Web Experimentation", "identifiers": "Chưa rõ"},
            "popular-products": {"vendors_products": "Optimizely; Web Experimentation", "identifiers": "Chưa rõ"},
        },
    )
    plans = resolver.resolve_rules(
        features,
        {"software-supply-chain": (existing,), "popular-products": ()},
        OBSERVED_AT,
    )
    assert len(plans) == 1
    assert plans[0].decision.kind == "duplicate_observation"
    assert plans[0].decision.incident_id == "inc-072529"
    assert plans[0].incident is not None
    assert "Optimizely; Web Experimentation" in plans[0].incident.identity_keys

    # Unrecognized fact type (alien_telemetry) still degrades to uncertain, and candidate-matched
    # uncertain outranks secondary rule's new_incident.
    alien_features = replace(
        features,
        message_id=81,
        facts=(
            ObservationFact(type="alien_telemetry", value="novel signal", claim_status="confirmed", evidence=("m3",)),
        ),
    )
    alien_plans = resolver.resolve_rules(
        alien_features,
        {"software-supply-chain": (existing,), "popular-products": ()},
        OBSERVED_AT,
    )
    assert len(alien_plans) == 1
    assert alien_plans[0].decision.kind == "uncertain"
    assert alien_plans[0].decision.candidate_ids == ("inc-072529",)

    combined = RunDigest._combine_rule_plans((
        resolver.resolve(replace(alien_features, matched_rule_ids=("software-supply-chain",)), (existing,), OBSERVED_AT),
        resolver.resolve(replace(alien_features, matched_rule_ids=("popular-products",)), (), OBSERVED_AT),
    ))
    assert combined.decision.kind == "uncertain"
    assert combined.decision.candidate_ids == ("inc-072529",)


def test_vendor_advisory_rule_populates_advisory_id_and_vendor_from_cve_and_product() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "vendor-security-advisory": DedupPolicy(
                True, "unlimited", ("advisory_id", "vendor"), ("cve", "affected_product", "exploitation"), ()
            ),
        },
        "rules",
        exclusive_rules=frozenset({"vendor-security-advisory"}),
    )
    features = replace(
        _features(90, identifiers=("CVE-2026-114938",), vendors_products=("Oracle; Java SE",)),
        matched_rule_ids=("vendor-security-advisory",),
        identity_by_rule={},
    )
    plans = resolver.resolve_rules(features, {"vendor-security-advisory": ()}, OBSERVED_AT)
    assert len(plans) == 1
    assert plans[0].decision.kind == "new_incident"
    assert plans[0].observation.features.identity_by_rule["vendor-security-advisory"] == {
        "advisory_id": "CVE-2026-114938",
        "vendor": "Oracle",
    }


def test_exclusive_rule_missing_identity_falls_back_to_non_exclusive_rules() -> None:
    features = replace(
        _features(
            72637,
            identifiers=("CVE-2026-114938",),
            vendors_products=(),
        ),
        matched_rule_ids=("vendor-security-advisory", "rce-lpe-vulnerability"),
    )
    resolver = IncidentResolver(
        _policy(),
        {
            "vendor-security-advisory": DedupPolicy(True, "unlimited", ("advisory_id", "vendor"), (), ()),
            "rce-lpe-vulnerability": DedupPolicy(True, "unlimited", ("identifiers",), (), ()),
        },
        "rules",
        exclusive_rules=frozenset({"vendor-security-advisory"}),
    )

    plans = resolver.resolve_rules(
        features,
        {"vendor-security-advisory": (), "rce-lpe-vulnerability": ()},
        OBSERVED_AT,
    )

    assert len(plans) == 1
    assert plans[0].decision.kind == "new_incident"
    assert plans[0].incident is not None
    assert plans[0].observation.features.matched_rule_ids == ("vendor-security-advisory", "rce-lpe-vulnerability")
    assert {item.rule_id for item in plans[0].rule_decisions} == {
        "rce-lpe-vulnerability",
        "vendor-security-advisory",
    }


def test_technical_detail_and_trigger_facts_are_non_material() -> None:
    candidate = _incident(
        "inc-java",
        identity_keys=("CVE-2026-114938",),
        current_facts=(
            ObservationFact(type="vulnerability", value="Java Base64 heap corruption", claim_status="confirmed", evidence=("m1",)),
        ),
    )
    features = _features(
        72643,
        identifiers=("CVE-2026-114938",),
        facts=(
            ObservationFact(type="technical_detail", value="Decoder offset bug", claim_status="confirmed", evidence=("m2",)),
            ObservationFact(type="trigger", value="Crafted input stream", claim_status="confirmed", evidence=("m2",)),
        ),
    )
    plan = _resolver().resolve(features, (candidate,), OBSERVED_AT)
    assert plan.decision.kind == "duplicate_observation"
    assert plan.decision.incident_id == "inc-java"





