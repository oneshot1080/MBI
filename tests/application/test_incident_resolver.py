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


def test_vendor_advisory_rule_rejects_pure_cve_and_accepts_explicit_advisory_id() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "vendor-bulletin": DedupPolicy(
                True,
                "unlimited",
                ("advisory_id", "vendor", "release_cycle"),
                ("cve", "affected_product", "exploitation"),
                (),
                identity_key_groups=(("advisory_id", "vendor"), ("release_cycle",)),
                secondary_ttl_hours=168,
            ),
        },
        "rules",
        exclusive_rules=frozenset({"vendor-bulletin"}),
    )
    pure_cve = replace(
        _features(90, identifiers=("CVE-2026-114938",), vendors_products=("Oracle; Java SE",)),
        matched_rule_ids=("vendor-bulletin",),
        identity_by_rule={},
    )
    cve_plans = resolver.resolve_rules(pure_cve, {"vendor-bulletin": ()}, OBSERVED_AT)
    assert len(cve_plans) == 1
    assert cve_plans[0].decision.kind == "uncertain"
    assert cve_plans[0].decision.reason_codes == ("missing_identity",)

    explicit_adv = replace(
        _features(91, identifiers=("CISCO-SA-2026-1001", "CVE-2026-114938"), vendors_products=("Cisco; IOS XE",)),
        matched_rule_ids=("vendor-bulletin",),
        identity_by_rule={},
    )
    adv_plans = resolver.resolve_rules(explicit_adv, {"vendor-bulletin": ()}, OBSERVED_AT)
    assert len(adv_plans) == 1
    assert adv_plans[0].decision.kind == "new_incident"
    assert adv_plans[0].observation.features.identity_by_rule["vendor-bulletin"] == {
        "advisory_id": "CISCO-SA-2026-1001",
        "vendor": "Cisco",
    }

    release_cycle = replace(
        _features(92, identifiers=("CVE-2026-22222",), vendors_products=("Microsoft; Windows",)),
        matched_rule_ids=("vendor-bulletin",),
        identity_by_rule={"vendor-bulletin": {"release_cycle": "microsoft:patch-tuesday:2026-11"}},
    )
    rc_plans = resolver.resolve_rules(release_cycle, {"vendor-bulletin": ()}, OBSERVED_AT)
    assert len(rc_plans) == 1
    assert rc_plans[0].decision.kind == "new_incident"

    # Versioned multi-flaw release cycle (e.g. Ruby 4.0.10): same release merges within 168h, next release splits
    ruby_a = replace(
        _features(72704, vendors_products=("Ruby; Ruby",), facts=()),
        matched_rule_ids=("vendor-bulletin",),
        identity_by_rule={"vendor-bulletin": {"release_cycle": "ruby:4.0.10"}},
    )
    ruby_plan_a = resolver.resolve_rules(ruby_a, {"vendor-bulletin": ()}, OBSERVED_AT - timedelta(hours=4))
    assert ruby_plan_a[0].decision.kind == "new_incident"
    assert ruby_plan_a[0].incident is not None

    ruby_b = replace(
        _features(72718, vendors_products=("Ruby; Ruby",), facts=()),
        matched_rule_ids=("vendor-bulletin",),
        identity_by_rule={"vendor-bulletin": {"release_cycle": "ruby:4.0.10"}},
    )
    ruby_plan_b = resolver.resolve_rules(ruby_b, {"vendor-bulletin": (ruby_plan_a[0].incident,)}, OBSERVED_AT)
    assert ruby_plan_b[0].decision.kind == "duplicate_observation"
    assert ruby_plan_b[0].decision.incident_id == ruby_plan_a[0].incident.incident_id

    ruby_next = replace(
        _features(72799, vendors_products=("Ruby; Ruby",), facts=()),
        matched_rule_ids=("vendor-bulletin",),
        identity_by_rule={"vendor-bulletin": {"release_cycle": "ruby:4.0.11"}},
    )
    assert resolver.resolve_rules(
        ruby_next, {"vendor-bulletin": (ruby_plan_a[0].incident,)}, OBSERVED_AT
    )[0].decision.kind == "new_incident"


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
    assert plans[0].observation.features.matched_rule_ids == ("rce-lpe-vulnerability",)
    assert {item.rule_id for item in plans[0].rule_decisions} == {"rce-lpe-vulnerability"}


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
    # Non-material facts from duplicate observation are still accumulated into current_facts
    assert plan.incident is not None
    fact_types = {f.type for f in plan.incident.current_facts}
    assert {"vulnerability", "technical_detail", "trigger"} <= fact_types


def test_feature_level_material_delta_and_fact_synonyms_trigger_material_update() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "asia-malware": DedupPolicy(
                True, "unlimited", ("malware",), ("victims", "actors", "malware"), ()
            ),
            "rce-lpe-vulnerability": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("cve", "affected_product", "exploitation"), ()
            ),
        },
        "rules",
    )
    campaign_inc = _incident(
        "inc-camp-1",
        identity_keys=("ValleyRAT",),
        current_facts=(
            ObservationFact(type="campaign", value="Phishing campaign", claim_status="confirmed", evidence=("m1",)),
        ),
    )
    # New actor and victim extracted at top-level features without fact.type == 'actors'
    update_features = replace(
        _features(
            72700,
            malware=("ValleyRAT",),
            actors=("Silver Fox",),
            victims=("Finance Sector Vietnam",),
            facts=(),
        ),
        matched_rule_ids=("asia-malware",),
        identity_by_rule={"asia-malware": {"malware": "ValleyRAT"}},
    )
    plan = resolver.resolve(update_features, (campaign_inc,), OBSERVED_AT)
    assert plan.decision.kind == "material_update"
    assert "Silver Fox" in plan.incident.identity_keys
    assert {f.type for f in plan.decision.material_facts} == {"actors", "victims"}

    # Plural/variant fact types ('affected_products', 'exploitation_status') match allowlist ('affected_product', 'exploitation')
    vuln_inc = _incident(
        "inc-vuln-1",
        identity_keys=("CVE-2026-5555",),
        current_facts=(),
    )
    vuln_features = replace(
        _features(
            72701,
            identifiers=("CVE-2026-5555",),
            vendors_products=("Fortinet; FortiOS",),
            facts=(
                ObservationFact(type="affected_products", value="FortiOS 7.4", claim_status="confirmed", evidence=("m2",)),
                ObservationFact(type="exploitation_status", value="Exploited in the wild", claim_status="confirmed", evidence=("m2",)),
            ),
        ),
        matched_rule_ids=("rce-lpe-vulnerability",),
        identity_by_rule={"rce-lpe-vulnerability": {"identifiers": "CVE-2026-5555", "vendors_products": "Fortinet; FortiOS"}},
    )
    vuln_plan = resolver.resolve(vuln_features, (vuln_inc,), OBSERVED_AT)
    assert vuln_plan.decision.kind == "material_update"
    assert len(vuln_plan.decision.material_facts) == 2


def test_combine_rule_plans_merges_facts_and_identities_across_same_target_subplans() -> None:
    candidate = _incident(
        "inc-shared",
        identity_keys=("CVE-2026-7777",),
        current_facts=(_background_fact(),),
    )
    exfil = _exfiltration_fact()
    extra_fact = ObservationFact(
        type="remediation",
        value="Upgrade to 2.0.1",
        claim_status="confirmed",
        evidence=("m2",),
    )
    plan_material = IncidentResolver(
        _policy(),
        {"r1": DedupPolicy(True, "unlimited", ("identifiers",), ("exfiltration_leak",), ())},
    ).resolve(
        replace(_features(90, identifiers=("CVE-2026-7777",), actors=("APT41",), facts=(exfil,)), matched_rule_ids=("r1",)),
        (candidate,),
        OBSERVED_AT,
    )
    plan_dup = IncidentResolver(
        _policy(),
        {"r2": DedupPolicy(True, "unlimited", ("identifiers",), (), ())},
    ).resolve(
        replace(_features(90, identifiers=("CVE-2026-7777",), vendors_products=("Acme; Gateway",), facts=(extra_fact,)), matched_rule_ids=("r2",)),
        (candidate,),
        OBSERVED_AT,
    )
    combined = RunDigest._combine_rule_plans((plan_material, plan_dup))
    assert combined.incident is not None
    for sub in combined.per_rule_plans:
        if sub.incident is not None:
            assert {f.type for f in sub.incident.current_facts} == {"scope_impact", "exfiltration_leak", "remediation"}
            assert "APT41" in sub.incident.identity_keys
            assert "Acme; Gateway" in sub.incident.identity_keys


def test_dispatch_incident_alerts_separates_previous_and_new_facts(monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from mbi.domain.incidents import IncidentDecision, IncidentRevision, Observation

    old_fact = _background_fact()
    new_fact = _exfiltration_fact()
    inc = _incident(
        "inc-alert-1",
        identity_keys=("CVE-2026-0001",),
        current_facts=(old_fact, new_fact),
    )
    obs = Observation(
        message_id=99,
        canonical_url="https://t.me/c/1/99",
        content_hash="h",
        features=_features(99, identifiers=("CVE-2026-0001",), facts=(old_fact, new_fact)),
        canonical_summary="Exfiltration update",
    )
    rev = IncidentRevision(
        revision_id="inc-alert-1-r000099",
        incident_id="inc-alert-1",
        observed_at=OBSERVED_AT,
        source_message_id=99,
        material_facts=(new_fact,),
    )
    decision = IncidentDecision(
        kind="material_update",
        incident_id="inc-alert-1",
        candidate_ids=("inc-alert-1",),
        reason_codes=("identity_match", "material_delta:exfiltration_leak"),
        identity_confidence=1.0,
        material_facts=(new_fact,),
    )
    plan = IncidentMutationPlan(observation=obs, decision=decision, incident=inc, revision=rev)

    captured: dict[str, object] = {}
    from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

    orig_eval = PublishRealtimeIncidentAlertUseCase.evaluate_update

    def spy_eval(self, **kwargs):
        captured.update(kwargs)
        return orig_eval(self, **kwargs)

    monkeypatch.setattr(PublishRealtimeIncidentAlertUseCase, "evaluate_update", spy_eval)

    class DummyPublisher:
        async def send_html(self, html: str, reply_to_message_id: int | None = None) -> int:
            return 500

    deps = SimpleNamespace(publisher=DummyPublisher(), operational_store=None)
    asyncio.run(RunDigest()._dispatch_incident_alerts((plan,), deps))  # type: ignore[arg-type]

    prev_types = [f["type"] for f in captured["previous_facts"]]  # type: ignore[index]
    new_types = [f["type"] for f in captured["new_facts"]]  # type: ignore[index]
    assert new_types == ["exfiltration_leak"]
    assert prev_types == ["scope_impact"]


def test_disjoint_cves_do_not_merge_on_shared_umbrella_vendor() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "rce-lpe-vulnerability": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("cve", "affected_product"), ()
            ),
        },
        "rules",
    )
    existing = _incident(
        incident_id="inc-070931",
        identity_keys=("CVE-2026-109618", "PHP", "PHP; PHP-FPM"),
        current_facts=(_background_fact(),),
    )
    new_php_release = replace(
        _features(
            72733,
            identifiers=("CVE-2026-129289",),
            vendors_products=("PHP", "PHP; PHP-FPM"),
            facts=(_exfiltration_fact(),),
        ),
        matched_rule_ids=("rce-lpe-vulnerability",),
        identity_by_rule={
            "rce-lpe-vulnerability": {
                "identifiers": "CVE-2026-129289",
                "vendors_products": "PHP; PHP-FPM",
            }
        },
    )
    plan = resolver.resolve(new_php_release, (existing,), OBSERVED_AT)
    assert plan.decision.kind == "new_incident"
    assert plan.incident is not None
    assert "PHP" not in plan.incident.identity_keys


def test_bare_umbrella_vendor_and_broad_keys_do_not_merge_unrelated_incidents() -> None:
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
        incident_id="inc-php-old",
        identity_keys=("PHP", "PHP; PHP", "Apache", "365", "AI model"),
        current_facts=(_background_fact(),),
    )
    unrelated_waf_bypass = replace(
        _features(
            72734,
            identifiers=(),
            vendors_products=("PHP; PHP 8.5.11", "Cloudflare; WAF"),
            facts=(_exfiltration_fact(),),
        ),
        matched_rule_ids=("popular-products",),
        identity_by_rule={
            "popular-products": {
                "identifiers": "Chưa rõ",
                "vendors_products": "PHP",
            }
        },
    )
    plan = resolver.resolve(unrelated_waf_bypass, (existing,), OBSERVED_AT)
    assert plan.decision.kind == "new_incident"


def test_bloated_black_hole_incident_blocks_weak_merges_but_allows_exact_cve() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "popular-products": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("scope_impact", "exfiltration_leak"), ()
            ),
        },
        "rules",
    )
    bloated_keys = tuple(f"Vendor{i}; Product{i}" for i in range(18)) + ("CVE-2026-109618", "Vendor0; SpecificApp")
    bloated = _incident(
        incident_id="inc-blackhole",
        identity_keys=bloated_keys,
        current_facts=(_background_fact(),),
    )

    weak_obs = replace(
        _features(
            72740,
            identifiers=(),
            vendors_products=("Vendor0; SpecificApp",),
            facts=(_exfiltration_fact(),),
        ),
        matched_rule_ids=("popular-products",),
        identity_by_rule={
            "popular-products": {"identifiers": "Chưa rõ", "vendors_products": "Vendor0; SpecificApp"}
        },
    )
    weak_plan = resolver.resolve(weak_obs, (bloated,), OBSERVED_AT)
    assert weak_plan.decision.kind == "new_incident"

    exact_cve_obs = replace(
        _features(
            72741,
            identifiers=("CVE-2026-109618",),
            vendors_products=("Vendor0; SpecificApp",),
            facts=(_exfiltration_fact(),),
        ),
        matched_rule_ids=("popular-products",),
        identity_by_rule={
            "popular-products": {"identifiers": "CVE-2026-109618", "vendors_products": "Vendor0; SpecificApp"}
        },
    )
    exact_plan = resolver.resolve(exact_cve_obs, (bloated,), OBSERVED_AT)
    assert exact_plan.decision.kind == "material_update"
    assert exact_plan.decision.incident_id == "inc-blackhole"


def test_identity_merge_excludes_broad_keys_placeholders_and_caps_non_stable_growth() -> None:
    from mbi.adapters.state.sqlite_store import _sanitize_identity_value
    from mbi.application.incidents import _merge_incident_identity_keys

    existing_keys = tuple(f"CustomApp{i}" for i in range(14))
    feats = _features(
        72742,
        identifiers=("CVE-2026-11111", "CVE-2026-XXXX", "CVE-2026-129289"),
        vendors_products=("PHP", "Apache", "Microsoft; Microsoft", "365", "UniqueApp1", "UniqueApp2", "UniqueApp3"),
    )
    merged = _merge_incident_identity_keys(existing_keys, feats)
    assert "CVE-2026-129289" in merged
    assert "CVE-2026-11111" not in merged
    assert "CVE-2026-XXXX" not in merged
    assert "PHP" not in merged
    assert "Apache" not in merged
    assert "Microsoft; Microsoft" not in merged
    assert "365" not in merged
    # Non-stable keys capped at 15 (14 existing + 1 new)
    non_stable = [k for k in merged if not k.startswith("CVE-")]
    assert len(non_stable) == 15

    # SQLite sanitizer preserves "Vendor; Product" pair and never emits bare umbrella vendor
    assert _sanitize_identity_value("Microsoft; Exchange Server") == ["Microsoft; Exchange Server"]
    assert _sanitize_identity_value("Apache") == []
    assert _sanitize_identity_value("CVE-2026-11111") == []
    assert _sanitize_identity_value("CVE-2026-129289, CVE-2026-129496") == ["CVE-2026-129289", "CVE-2026-129496"]
    assert _sanitize_identity_value("Roundcube Webmail|ImageMagick") == ["Roundcube Webmail", "ImageMagick"]


def test_lifecycle_gate_suppresses_product_and_exploitation_paraphrases_but_keeps_real_escalation() -> None:
    policy = IncidentPolicyConfig(
        mode="enforce",
        identity_threshold=0.95,
        duplicate_threshold=0.98,
        entity_aliases={"coldriver": "cold relic"},
    )
    resolver = IncidentResolver(
        policy,
        {
            "rce-lpe-vulnerability": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("cve", "affected_product", "exploitation"), ()
            ),
            "asia-malware": DedupPolicy(
                True, "unlimited", ("malware",), ("victims", "actors", "malware"), ()
            ),
        },
        "rules",
    )

    nginx_inc = _incident(
        "inc-072666",
        identity_keys=("CVE-2026-123007", "CVE-2026-123633", "F5; NGINX Open Source", "F5; NGINX Plus"),
        current_facts=(
            ObservationFact(type="affected_product", value="NGINX Open Source", claim_status="confirmed", evidence=("m1",)),
            ObservationFact(type="exploitation_status", value="Đã có public PoC exploit, chưa ghi nhận khai thác thực tế", claim_status="confirmed", evidence=("m1",)),
        ),
    )

    # 1. Paraphrased product ("NGINX 1.30.7") and same/lower exploitation ("Chưa ghi nhận khai thác") -> duplicate_observation
    re_report = replace(
        _features(
            72992,
            identifiers=("CVE-2026-123633",),
            vendors_products=("F5; NGINX",),
            facts=(
                ObservationFact(type="affected_product", value="NGINX 1.30.7", claim_status="confirmed", evidence=("m2",)),
                ObservationFact(type="exploitation_status", value="Hiện chưa có bằng chứng bị khai thác trong thực tế", claim_status="confirmed", evidence=("m2",)),
            ),
        ),
        matched_rule_ids=("rce-lpe-vulnerability",),
        identity_by_rule={"rce-lpe-vulnerability": {"identifiers": "CVE-2026-123633", "vendors_products": "F5; NGINX"}},
    )
    dup_plan = resolver.resolve(re_report, (nginx_inc,), OBSERVED_AT)
    assert dup_plan.decision.kind == "duplicate_observation"

    # 2. Downstream vendor impact ("Synology DSM") -> genuine scope expansion (material_update)
    synology_obs = replace(
        _features(
            72710,
            identifiers=("CVE-2026-123007",),
            vendors_products=("Synology; DSM",),
            facts=(
                ObservationFact(type="affected_product", value="Synology DSM", claim_status="confirmed", evidence=("m3",)),
            ),
        ),
        matched_rule_ids=("rce-lpe-vulnerability",),
        identity_by_rule={"rce-lpe-vulnerability": {"identifiers": "CVE-2026-123007", "vendors_products": "Synology; DSM"}},
    )
    scope_plan = resolver.resolve(synology_obs, (nginx_inc,), OBSERVED_AT)
    assert scope_plan.decision.kind == "material_update"
    assert [f.value for f in scope_plan.decision.material_facts] == ["Synology DSM"]

    # 3. Escalation from PoC (level 1) -> Active Exploitation (level 2) -> material_update
    itw_obs = replace(
        _features(
            72750,
            identifiers=("CVE-2026-123007",),
            vendors_products=("F5; NGINX",),
            facts=(
                ObservationFact(type="exploitation_status", value="Đang bị khai thác ngoài thực tế", claim_status="confirmed", evidence=("m4",)),
            ),
        ),
        matched_rule_ids=("rce-lpe-vulnerability",),
        identity_by_rule={"rce-lpe-vulnerability": {"identifiers": "CVE-2026-123007", "vendors_products": "F5; NGINX"}},
    )
    esc_plan = resolver.resolve(itw_obs, (nginx_inc,), OBSERVED_AT)
    assert esc_plan.decision.kind == "material_update"

    # 4. Alias actor ("COLDRIVER" == "Cold Relic") and paraphrased region victims -> duplicate_observation
    camp_inc = _incident(
        "inc-072973",
        identity_keys=("KuboShell", "Cold Relic"),
        current_facts=(
            ObservationFact(type="victims", value="Cyprus, Saudi Arabia, healthcare", claim_status="confirmed", evidence=("m1",)),
        ),
    )
    camp_re_report = replace(
        _features(
            72975,
            malware=("KuboShell",),
            actors=("COLDRIVER",),
            victims=("các tổ chức y tế Saudi", "tổ chức tại Cyprus"),
            facts=(),
        ),
        matched_rule_ids=("asia-malware",),
        identity_by_rule={"asia-malware": {"malware": "KuboShell"}},
    )
    camp_plan = resolver.resolve(camp_re_report, (camp_inc,), OBSERVED_AT)
    assert camp_plan.decision.kind == "duplicate_observation"


def test_misattribution_guards_block_broad_platforms_stale_products_and_secondary_malware() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "vendor-security-advisory": DedupPolicy(
                True, "unlimited", ("advisory_id", "vendor"), ("cve", "affected_product"), ()
            ),
            "technology-vendor-exposure": DedupPolicy(
                True, "unlimited", ("vendors_products", "identifiers"), ("affected_product",), ()
            ),
            "android-banking-malware": DedupPolicy(
                True, "unlimited", ("malware",), ("malware",), ()
            ),
        },
        "rules",
    )

    # 1. PAN-SA-2026-0015 must NOT merge into 24-day-old PAN-OS incident inc-071664
    old_panos = _incident(
        "inc-071664",
        last_seen_at=OBSERVED_AT - timedelta(days=24),
        identity_keys=("Palo Alto Networks; PAN-OS",),
        current_facts=(_background_fact(),),
    )
    pan_sa = replace(
        _features(
            72995,
            identifiers=("PAN-SA-2026-0015",),
            vendors_products=("Palo Alto Networks; PAN-OS",),
            facts=(ObservationFact(type="affected_product", value="PAN-OS", claim_status="confirmed", evidence=("m",)),),
        ),
        matched_rule_ids=("vendor-security-advisory",),
        identity_by_rule={"vendor-security-advisory": {"advisory_id": "PAN-SA-2026-0015", "vendor": "Palo Alto Networks"}},
    )
    assert resolver.resolve(pan_sa, (old_panos,), OBSERVED_AT).decision.kind == "new_incident"

    # 2. Broad OS platform ("Google; Android") must NOT merge Android Camera2 gyroscope study into Meta Muse
    meta_muse = _incident(
        "inc-072922",
        identity_keys=("Meta; Muse", "Google; Android", "Apple; macOS"),
        current_facts=(_background_fact(),),
    )
    android_gyro = replace(
        _features(
            72940,
            vendors_products=("Google; Android",),
            facts=(ObservationFact(type="affected_product", value="Android 16", claim_status="confirmed", evidence=("m",)),),
        ),
        matched_rule_ids=("technology-vendor-exposure",),
        identity_by_rule={"technology-vendor-exposure": {"vendors_products": "Google; Android", "identifiers": "Chưa rõ"}},
    )
    assert resolver.resolve(android_gyro, (meta_muse,), OBSERVED_AT).decision.kind == "new_incident"

    # 3. Primary malware "Bazuka" mentioning "ArcticRAT" for comparison must NOT merge into ArcticRAT
    arctic_inc = _incident(
        "inc-072490",
        identity_keys=("ArcticRAT",),
        current_facts=(_background_fact(),),
    )
    bazuka_obs = replace(
        _features(
            72795,
            malware=("Bazuka", "ArcticRAT"),
            facts=(),
        ),
        summary="Bazuka là framework mã độc Android mới sử dụng fake overlay. ArcticRAT cũng tích hợp LLM.",
        matched_rule_ids=("android-banking-malware",),
        identity_by_rule={"android-banking-malware": {"malware": "Bazuka"}},
    )
    assert resolver.resolve(bazuka_obs, (arctic_inc,), OBSERVED_AT).decision.kind == "new_incident"


def test_per_vendor_patch_blackhole_cve_guard_and_major_cyber_intrusion() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "vendor-security-advisory": DedupPolicy(
                True, "unlimited", ("advisory_id", "vendor"), ("cve", "affected_product", "exploitation"), ()
            ),
            "major-cyber-intrusion": DedupPolicy(
                True, 168, ("victims",), ("victims", "actors", "malware", "impact"), ()
            ),
        },
        "rules",
    )

    # 1. Monster multi-CVE black-hole (18 keys, 5 mixed CVEs) must NOT hijack secondary CVE-2026-46300
    monster_keys = (
        "CVE-2026-109618", "CVE-2026-109619", "CVE-2026-41709", "CVE-2026-46300", "CVE-2026-115560",
        *(f"Vendor{i}; Product{i}" for i in range(13)),
    )
    monster = _incident(
        "inc-070931",
        identity_keys=monster_keys,
        current_facts=(
            ObservationFact(type="patch", value="Bản vá PHP 8.5.12 đã phát hành", claim_status="confirmed", evidence=("m1",)),
        ),
    )
    pan_fragnesia = replace(
        _features(
            73000,
            identifiers=("CVE-2026-46300", "Fragnesia"),
            vendors_products=("Palo Alto Networks; PAN-OS",),
            facts=(
                ObservationFact(type="cve", value="CVE-2026-46300", claim_status="confirmed", evidence=("m",)),
                ObservationFact(type="patch", value="Palo Alto Networks phát hành bản vá PAN-OS", claim_status="confirmed", evidence=("m",)),
            ),
        ),
        matched_rule_ids=("vendor-security-advisory",),
        identity_by_rule={"vendor-security-advisory": {"advisory_id": "CVE-2026-46300", "vendor": "Palo Alto Networks"}},
    )
    assert resolver.resolve(pan_fragnesia, (monster,), OBSERVED_AT).decision.kind == "new_incident"

    # 2. Per-vendor downstream patch on a clean single-CVE incident triggers material_update (patch_released)
    clean_fragnesia = _incident(
        "inc-fragnesia",
        identity_keys=("CVE-2026-46300", "Linux; Linux kernel"),
        current_facts=(
            ObservationFact(type="exploitation_status", value="Đang bị khai thác ngoài thực tế", claim_status="confirmed", evidence=("m1",)),
            ObservationFact(type="patch", value="Linux kernel đã phát hành bản vá", claim_status="confirmed", evidence=("m1",)),
        ),
    )
    pan_patch_plan = resolver.resolve(pan_fragnesia, (clean_fragnesia,), OBSERVED_AT)
    assert pan_patch_plan.decision.kind == "material_update"
    assert any(f.type == "patch_released" for f in pan_patch_plan.decision.material_facts)

    # 3. major-cyber-intrusion populates victim identity without requiring CVE or actors
    cia_obs = replace(
        _features(
            73001,
            victims=("CIA", "United States intelligence agencies"),
            facts=(
                ObservationFact(type="impact", value="Một hệ thống không phân loại của CIA bị xâm nhập", claim_status="unverified", evidence=("m",)),
            ),
        ),
        matched_rule_ids=("major-cyber-intrusion",),
        identity_by_rule={},
    )
    cia_plan = resolver.resolve(cia_obs, (), OBSERVED_AT)
    assert cia_plan.decision.kind == "new_incident"
    assert cia_plan.observation.features.identity_by_rule["major-cyber-intrusion"] == {"victims": "CIA"}


def test_four_core_rules_tiered_dedup_and_guards() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "vulnerability": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("cve", "affected_product", "exploitation"), (),
                identity_key_groups=(("identifiers",), ("vendors_products",)),
                secondary_ttl_hours=72,
            ),
            "malware": DedupPolicy(
                True, "unlimited", ("malware", "actors", "victims", "vendors_products"), ("victims", "actors", "malware"), (),
                identity_key_groups=(("malware",), ("actors", "victims"), ("actors", "vendors_products"), ("vendors_products",)),
                secondary_ttl_hours=168,
            ),
            "cyber-intrusion": DedupPolicy(
                True, 336, ("victims", "actors", "vendors_products"), ("victims", "actors", "malware", "impact"), (),
                identity_key_groups=(("victims",), ("actors", "vendors_products"), ("actors", "victims")),
                secondary_ttl_hours=168,
            ),
        },
        "rules",
    )

    # 1. vulnerability: product-only fallback merges within 72h, splits > 72h
    recent_vuln = _incident("inc-0day", last_seen_at=OBSERVED_AT - timedelta(hours=24), identity_keys=("Fortinet; FortiOS",))
    stale_vuln = _incident("inc-old-vuln", last_seen_at=OBSERVED_AT - timedelta(hours=96), identity_keys=("Fortinet; FortiOS",))
    prod_only = replace(
        _features(74001, vendors_products=("Fortinet; FortiOS",), facts=()),
        matched_rule_ids=("vulnerability",),
    )
    assert resolver.resolve(prod_only, (recent_vuln,), OBSERVED_AT).decision.kind == "duplicate_observation"
    assert resolver.resolve(prod_only, (stale_vuln,), OBSERVED_AT).decision.kind == "new_incident"

    # 2. malware: multi-variant APT campaign (Turla CerealBox -> CerealNeuron on Microsoft; Exchange Server) merges within 168h
    turla_inc = _incident(
        "inc-turla",
        last_seen_at=OBSERVED_AT - timedelta(days=3),
        identity_keys=("Turla", "CerealBox", "Microsoft; Exchange Server"),
    )
    turla_variant = replace(
        _features(74002, malware=("CerealNeuron",), actors=("Turla",), vendors_products=("Microsoft; Exchange Server",), facts=()),
        matched_rule_ids=("malware",),
    )
    turla_plan = resolver.resolve(turla_variant, (turla_inc,), OBSERVED_AT)
    assert turla_plan.decision.kind in {"material_update", "duplicate_observation"}
    assert turla_plan.decision.incident_id == "inc-turla"

    # 2b. Unnamed malicious NuGet package campaign stays under `malware` via specific vendors_products fallback (168h),
    #     while broad platform ("Microsoft; Windows") alone is still rejected as missing_identity
    nuget_1 = replace(
        _features(72944, vendors_products=("NuGet; NuGet packages", "GitHub; GitHub"), facts=()),
        matched_rule_ids=("malware",),
    )
    nuget_plan_1 = resolver.resolve(nuget_1, (), OBSERVED_AT - timedelta(hours=12))
    assert nuget_plan_1.decision.kind == "new_incident"
    assert nuget_plan_1.incident is not None

    nuget_2 = replace(
        _features(73105, vendors_products=("NuGet; NuGet packages", "Microsoft; Windows"), facts=()),
        matched_rule_ids=("malware",),
    )
    nuget_plan_2 = resolver.resolve(nuget_2, (nuget_plan_1.incident,), OBSERVED_AT)
    assert nuget_plan_2.decision.kind in {"material_update", "duplicate_observation"}
    assert nuget_plan_2.decision.incident_id == nuget_plan_1.incident.incident_id

    broad_mw = replace(
        _features(74009, vendors_products=("Microsoft; Windows",), facts=()),
        matched_rule_ids=("malware",),
    )
    assert resolver.resolve(broad_mw, (), OBSERVED_AT).decision.reason_codes == ("missing_identity",)

    # 3. cyber-intrusion: broad victim ("ngân hàng") rejected alone, specific victim ("Vietcombank") merges <=336h, splits >336h
    broad_intrusion = replace(
        _features(74003, victims=("ngân hàng",), facts=()),
        matched_rule_ids=("cyber-intrusion",),
    )
    assert resolver.resolve(broad_intrusion, (), OBSERVED_AT).decision.reason_codes == ("missing_identity",)

    vcb_recent = _incident("inc-vcb", last_seen_at=OBSERVED_AT - timedelta(days=5), identity_keys=("Vietcombank",))
    vcb_stale = _incident("inc-vcb-old", last_seen_at=OBSERVED_AT - timedelta(days=20), identity_keys=("Vietcombank",))
    vcb_follow = replace(
        _features(74004, victims=("Vietcombank",), facts=()),
        matched_rule_ids=("cyber-intrusion",),
    )
    assert resolver.resolve(vcb_follow, (vcb_recent,), OBSERVED_AT).decision.incident_id == "inc-vcb"
    assert resolver.resolve(vcb_follow, (vcb_stale,), OBSERVED_AT).decision.kind == "new_incident"


def test_uncertain_reduction_fixes_release_backfill_standalone_product_and_tie_breaker() -> None:
    resolver = IncidentResolver(
        _policy(),
        {
            "vulnerability": DedupPolicy(
                True, "unlimited", ("identifiers", "vendors_products"), ("cve", "affected_product", "exploitation"), (),
                identity_key_groups=(("identifiers",), ("vendors_products",)),
                secondary_ttl_hours=72,
            ),
            "cyber-intrusion": DedupPolicy(
                True, 336, ("victims", "actors", "vendors_products"), ("victims", "actors", "malware", "impact"), (),
                identity_key_groups=(("victims",), ("actors", "vendors_products"), ("actors", "victims"), ("vendors_products",), ("actors",)),
                secondary_ttl_hours=168,
            ),
            "vendor-bulletin": DedupPolicy(
                True, "unlimited", ("advisory_id", "vendor", "release_cycle"), ("cve", "affected_product", "exploitation"), (),
                identity_key_groups=(("advisory_id", "vendor"), ("release_cycle",)),
                secondary_ttl_hours=168,
            ),
        },
        "rules",
        exclusive_rules=frozenset({"vendor-bulletin"}),
    )

    # Fix A: vendor-bulletin auto-backfills release_cycle from version or observed month when omitted
    serv_u = replace(
        _features(72985, identifiers=("CVE-2026-82316",), vendors_products=("SolarWinds; Serv-U",), facts=()),
        summary="SolarWinds phát hành Serv-U 2026.4 để vá 18 lỗ hổng.",
        matched_rule_ids=("vendor-bulletin",),
        identity_by_rule={},
    )
    serv_u_plan = resolver.resolve_rules(serv_u, {"vendor-bulletin": ()}, OBSERVED_AT)
    assert serv_u_plan[0].decision.kind == "new_incident"
    assert serv_u_plan[0].observation.features.identity_by_rule["vendor-bulletin"]["release_cycle"] == "serv-u:2026.4"

    apache_multi = replace(
        _features(72948, identifiers=("CVE-2026-86155",), vendors_products=("Apache; Apache Jena Fuseki",), facts=()),
        summary="Apache phát hành bản cập nhật bảo mật cho 9 dự án.",
        matched_rule_ids=("vendor-bulletin",),
        identity_by_rule={},
    )
    apache_plan = resolver.resolve_rules(apache_multi, {"vendor-bulletin": ()}, OBSERVED_AT)
    assert apache_plan[0].decision.kind == "new_incident"
    assert apache_plan[0].observation.features.identity_by_rule["vendor-bulletin"]["release_cycle"] == "apache-jena-fuseki:security-update:2026-08"

    # Fix B: standalone single product ("Drupal; Drupal") works, while broad ("Microsoft; Windows", "GitHub; GitHub") stay blocked
    drupal_obs = replace(_features(72997, vendors_products=("Drupal; Drupal",), facts=()), matched_rule_ids=("vulnerability",))
    assert resolver.resolve(drupal_obs, (), OBSERVED_AT).decision.kind == "new_incident"

    win_obs = replace(_features(72869, vendors_products=("Microsoft; Windows",), facts=()), matched_rule_ids=("vulnerability",))
    gh_obs = replace(_features(72714, vendors_products=("GitHub; GitHub",), facts=()), matched_rule_ids=("vulnerability",))
    assert resolver.resolve(win_obs, (), OBSERVED_AT).decision.reason_codes == ("missing_identity",)
    assert resolver.resolve(gh_obs, (), OBSERVED_AT).decision.reason_codes == ("missing_identity",)

    # Fix C: multiple_candidates tie-breaker resolves strictly higher entity overlap (VMware 2-CVE bulletin),
    #        while equal-overlap 2-vendor CISA KEV stays uncertain (multiple_candidates)
    vmware_rich = _incident("inc-vmw-rich", identity_keys=("CVE-2026-123903", "CVE-2026-123890", "VMware; vCenter Server", "VMware; ESX"))
    other_single = _incident("inc-vmw-single", identity_keys=("CVE-2026-123903",))
    vmware_obs = replace(
        _features(72971, identifiers=("CVE-2026-123903", "CVE-2026-123890"), vendors_products=("VMware; vCenter Server", "VMware; ESX"), facts=()),
        matched_rule_ids=("vulnerability",),
    )
    vmw_plan = resolver.resolve(vmware_obs, (other_single, vmware_rich), OBSERVED_AT)
    assert vmw_plan.decision.incident_id == "inc-vmw-rich"

    kev_a = _incident("inc-monai", identity_keys=("CVE-2026-133968", "MONAI; MONAI Label"))
    kev_b = _incident("inc-nable", identity_keys=("CVE-2026-134624", "N-able; MailAssure"))
    kev_both = replace(
        _features(72947, identifiers=("CVE-2026-133968", "CVE-2026-134624"), vendors_products=("MONAI; MONAI Label", "N-able; MailAssure"), facts=()),
        matched_rule_ids=("vulnerability",),
    )
    kev_plan = resolver.resolve(kev_both, (kev_a, kev_b), OBSERVED_AT)
    assert kev_plan.decision.kind == "uncertain"
    assert kev_plan.decision.reason_codes == ("multiple_candidates",)

    # Fix D: cyber-intrusion accepts specific actors or specific vendors_products fallback
    cold = replace(_features(72745, actors=("Cold Relic", "COLDRIVER"), facts=()), matched_rule_ids=("cyber-intrusion",))
    cyberpower = replace(_features(72954, vendors_products=("CyberPower; PowerPanel Business",), facts=()), matched_rule_ids=("cyber-intrusion",))
    assert resolver.resolve(cold, (), OBSERVED_AT).decision.kind == "new_incident"
    assert resolver.resolve(cyberpower, (), OBSERVED_AT).decision.kind == "new_incident"








def test_for_snapshot_tolerates_malformed_dedup_payload() -> None:
    """A snapshot is external data: bad shapes must fall back, not raise."""
    from types import MappingProxyType

    from mbi.domain.models import AnalysisPolicy, AnalysisRule

    policy = AnalysisPolicy(
        rules_hash="bad-dedup",
        rules=(
            AnalysisRule(
                id="unstable",
                priority="high",
                description="Rule with a hand-edited dedup block.",
                criteria=MappingProxyType({}),
                dedup=MappingProxyType(
                    {
                        "enabled": True,
                        "ttl_hours": ["not", "a", "ttl"],
                        "identity_fields": "identifiers",
                        "identity_key_groups": "group",
                        "secondary_ttl_hours": object(),
                    }
                ),
            ),
        ),
    )

    resolver = _resolver().for_snapshot(policy)

    assert resolver.identity_fields("unstable") == ()
    assert resolver.identity_key_groups("unstable") == ()


def test_for_snapshot_reads_a_well_formed_dedup_payload() -> None:
    from types import MappingProxyType

    from mbi.domain.models import AnalysisPolicy, AnalysisRule

    policy = AnalysisPolicy(
        rules_hash="good-dedup",
        rules=(
            AnalysisRule(
                id="stable",
                priority="high",
                description="Rule with a normal dedup block.",
                criteria=MappingProxyType({}),
                dedup=MappingProxyType(
                    {
                        "enabled": True,
                        "ttl_hours": "48",
                        "identity_fields": ["identifiers", "malware"],
                        "identity_key_groups": [["vendor", "product"]],
                        "secondary_ttl_hours": "12",
                    }
                ),
            ),
        ),
    )

    resolver = _resolver().for_snapshot(policy)

    assert resolver.identity_fields("stable") == (
        "identifiers",
        "malware",
        "vendor",
        "product",
    )
    assert resolver.identity_key_groups("stable") == (("vendor", "product"),)
