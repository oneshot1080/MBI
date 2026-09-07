"""Deterministic incident identity and material-delta resolver.

Pure application policy with no store, IO, or network access. The policy
object enters through the constructor (it carries TTLs, thresholds, the
material-fact allowlist, and entity aliases); :meth:`IncidentResolver.resolve`
then maps ``(features, candidates, observed_at)`` to an
:class:`IncidentMutationPlan`.

Conservative rules:

- Canonicalization: stable identifiers to uppercase, domains to lowercase
  IDNA, entities to collapsed whitespace/casefold with config aliases, facts
  to ``(type, value, claim_status)`` triples. No fuzzy matching.
- Candidate order is normalized by incident ID, so input order never matters.
- Exact URL/hash alone never merges cross-source incidents; identity overlap
  is always required and several eligible candidates mean ``uncertain``.
- TTLs: stable (CVE) identifiers never expire; attack/breach/ransomware use
  ``attack_ttl_days``; campaign/malware use ``campaign_ttl_days``; everything
  else uses ``generic_ttl_days``. An explicit ``continuation`` fact can keep
  one clear match eligible; a lone actor/victim overlap cannot.
- Only ``policy.material_fact_types`` can constitute a material delta. A new
  fact with an unknown type fails open to ``uncertain``.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from datetime import datetime

from mbi.configuration.models import IncidentPolicyConfig
from mbi.domain.incidents import (
    Incident,
    IncidentDecision,
    IncidentMutationPlan,
    IncidentRevision,
    Observation,
    ObservationFact,
    ObservationFeatures,
)

__all__ = ["IncidentResolver"]

_CVE_RE = re.compile(r"^CVE-\d{4}-\d+$")
_STABLE_EVENT_TYPES = frozenset({"cve", "advisory", "vulnerability"})
_ATTACK_EVENT_TYPES = frozenset({"attack", "breach", "ransomware"})
_CAMPAIGN_EVENT_TYPES = frozenset({"campaign", "malware", "malware_activity"})
_AUTHORITATIVE_ROLES = frozenset({"official", "authoritative", "government"})
_CONTINUATION_FACT_TYPE = "continuation"


def _normalize_identifier(value: str) -> str:
    """Uppercase stable IDs; lowercase IDNA for bare domains."""
    text = value.strip()
    if "." in text and " " not in text and "/" not in text and ":" not in text:
        try:
            return text.lower().encode("idna").decode("ascii")
        except (UnicodeError, ValueError):
            return text.lower()
    return text.upper()


def _collapse_entity(value: str) -> str:
    return " ".join(value.strip().split()).casefold()


def _alias_map(aliases: Mapping[str, str]) -> dict[str, str]:
    return {_collapse_entity(key): _collapse_entity(val) for key, val in aliases.items()}


def _normalize_entity(value: str, aliases: Mapping[str, str]) -> str:
    collapsed = _collapse_entity(value)
    return _alias_map(aliases).get(collapsed, collapsed)


def _fact_key(fact: ObservationFact) -> tuple[str, str, str]:
    fact_type = fact.type.strip().lower()
    value = " ".join(fact.value.strip().split())
    claim = fact.claim_status.strip().lower()
    return (fact_type, value, claim)


def _is_stable_identifier(canonical_id: str) -> bool:
    return _CVE_RE.match(canonical_id) is not None


def _ttl_days(
    event_type: str,
    has_stable_overlap: bool,
    policy: IncidentPolicyConfig,
) -> int | None:
    if has_stable_overlap or event_type.strip().lower() in _STABLE_EVENT_TYPES:
        return None
    normalized = event_type.strip().lower()
    if normalized in _ATTACK_EVENT_TYPES:
        return policy.attack_ttl_days
    if normalized in _CAMPAIGN_EVENT_TYPES:
        return policy.campaign_ttl_days
    return policy.generic_ttl_days


def _is_authoritative(features: ObservationFeatures, policy: IncidentPolicyConfig) -> bool:
    role = features.source_role.strip().lower()
    if role in _AUTHORITATIVE_ROLES:
        return True
    authorities = {_normalize_identifier(source) for source in policy.authoritative_sources}
    return _normalize_identifier(role) in authorities


def _has_continuation(features: ObservationFeatures) -> bool:
    return any(fact.type.strip().lower() == _CONTINUATION_FACT_TYPE for fact in features.facts)


def _content_hash(features: ObservationFeatures) -> str:
    parts = [
        features.event_type.strip().lower(),
        ",".join(sorted(_normalize_identifier(v) for v in features.identifiers)),
        ",".join(sorted(features.actors)),
        ",".join(sorted(features.malware)),
        ",".join(sorted(features.victims)),
        ",".join(f"{'/'.join(_fact_key(f))}" for f in sorted(features.facts, key=_fact_key)),
        str(features.message_id),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _identity_confidence(
    features: ObservationFeatures,
    incident: Incident,
    aliases: Mapping[str, str],
) -> tuple[float, bool]:
    """Return (confidence, has_stable_overlap) for one candidate."""
    if incident.event_type.strip().lower() != features.event_type.strip().lower():
        return (0.0, False)
    feature_ids = {_normalize_identifier(v) for v in features.identifiers}
    incident_ids = {_normalize_identifier(v) for v in incident.identity_keys}
    overlap = feature_ids & incident_ids
    if overlap:
        return (1.0, True) if any(_is_stable_identifier(v) for v in overlap) else (0.99, False)
    incident_entities = {_normalize_entity(v, aliases) for v in incident.identity_keys}
    malware = {_normalize_entity(v, aliases) for v in features.malware}
    actors = {_normalize_entity(v, aliases) for v in features.actors}
    victims = {_normalize_entity(v, aliases) for v in features.victims}
    vendors = {_normalize_entity(v, aliases) for v in features.vendors_products}
    if malware & incident_entities:
        return (0.97, False)
    actor_hit = bool(actors & incident_entities)
    victim_hit = bool((victims | vendors) & incident_entities)
    if actor_hit and victim_hit:
        return (0.96, False)
    return (0.0, False)


def _within_ttl(incident: Incident, observed_at: datetime, ttl_days: int | None) -> bool:
    if ttl_days is None:
        return True
    delta_seconds = (observed_at - incident.last_seen_at).total_seconds()
    if delta_seconds < 0:
        return True
    return delta_seconds <= float(ttl_days) * 86400.0


class IncidentResolver:
    """Pure deterministic resolver; policy enters through the constructor."""

    def __init__(self, policy: IncidentPolicyConfig) -> None:
        self._policy = policy

    def resolve(
        self,
        features: ObservationFeatures,
        candidates: tuple[Incident, ...],
        observed_at: datetime,
        source_url: str | None = None,
    ) -> IncidentMutationPlan:
        ordered = tuple(sorted(candidates, key=lambda item: item.incident_id))
        candidate_ids = tuple(item.incident_id for item in ordered)
        observation = Observation(
            message_id=features.message_id,
            canonical_url=source_url,
            content_hash=_content_hash(features),
            features=features,
        )
        if not ordered:
            incident = self._new_incident(features, observed_at)
            decision = IncidentDecision(
                kind="new_incident",
                incident_id=incident.incident_id,
                candidate_ids=(),
                reason_codes=("no_candidate",),
                identity_confidence=0.0,
                material_facts=(),
            )
            return IncidentMutationPlan(
                observation=observation, decision=decision, incident=incident, revision=None
            )

        scored = [
            (item, *_identity_confidence(features, item, self._policy.entity_aliases))
            for item in ordered
        ]
        matched = [
            (item, conf, stable)
            for item, conf, stable in scored
            if conf >= self._policy.identity_threshold
        ]
        if not matched:
            incident = self._new_incident(features, observed_at)
            decision = IncidentDecision(
                kind="new_incident",
                incident_id=incident.incident_id,
                candidate_ids=candidate_ids,
                reason_codes=("no_identity_match",),
                identity_confidence=max((conf for _, conf, _ in scored), default=0.0),
                material_facts=(),
            )
            return IncidentMutationPlan(
                observation=observation, decision=decision, incident=incident, revision=None
            )

        continuation = _has_continuation(features)
        eligible: list[tuple[Incident, float]] = []
        expired: list[tuple[Incident, float]] = []
        for item, conf, stable in matched:
            ttl = _ttl_days(features.event_type, stable, self._policy)
            if _within_ttl(item, observed_at, ttl):
                eligible.append((item, conf))
            elif continuation:
                eligible.append((item, conf))
            else:
                expired.append((item, conf))
        if continuation and len(eligible) != 1:
            best = max((conf for _, conf in eligible), default=0.0)
            return self._uncertain(observation, candidate_ids, ("continuation_ambiguous",), best)
        if not eligible:
            best = max((conf for _, conf in expired), default=0.0)
            incident = self._new_incident(features, observed_at)
            decision = IncidentDecision(
                kind="new_incident",
                incident_id=incident.incident_id,
                candidate_ids=candidate_ids,
                reason_codes=("ttl_expired",),
                identity_confidence=best,
                material_facts=(),
            )
            return IncidentMutationPlan(
                observation=observation, decision=decision, incident=incident, revision=None
            )
        if len(eligible) > 1:
            best = max(conf for _, conf in eligible)
            return self._uncertain(observation, candidate_ids, ("multiple_candidates",), best)

        item, confidence = eligible[0]
        return self._decide_single(
            observation, features, item, confidence, candidate_ids, observed_at
        )

    def _decide_single(
        self,
        observation: Observation,
        features: ObservationFeatures,
        item: Incident,
        confidence: float,
        candidate_ids: tuple[str, ...],
        observed_at: datetime,
    ) -> IncidentMutationPlan:
        allowlist = {entry.strip().lower() for entry in self._policy.material_fact_types}
        existing = {_fact_key(fact) for fact in item.current_facts}
        new_facts = [fact for fact in features.facts if _fact_key(fact) not in existing]
        unknown = [fact for fact in new_facts if fact.type.strip().lower() not in allowlist]
        if unknown:
            return self._uncertain(observation, candidate_ids, ("unknown_fact_type",), confidence)
        material = sorted(
            (fact for fact in new_facts if fact.type.strip().lower() in allowlist),
            key=_fact_key,
        )
        if material:
            merged = sorted(
                {_fact_key(fact): fact for fact in (*item.current_facts, *material)}.values(),
                key=_fact_key,
            )
            updated = Incident(
                incident_id=item.incident_id,
                event_type=item.event_type,
                first_seen_at=item.first_seen_at,
                last_seen_at=max(item.last_seen_at, observed_at),
                identity_keys=item.identity_keys,
                current_facts=tuple(merged),
            )
            revision = IncidentRevision(
                revision_id=f"{item.incident_id}-r{features.message_id:06d}",
                incident_id=item.incident_id,
                observed_at=observed_at,
                source_message_id=features.message_id,
                material_facts=tuple(material),
            )
            reason_codes = tuple(
                sorted(("identity_match", *(f"material_delta:{fact.type}" for fact in material)))
            )
            decision = IncidentDecision(
                kind="material_update",
                incident_id=item.incident_id,
                candidate_ids=candidate_ids,
                reason_codes=reason_codes,
                identity_confidence=confidence,
                material_facts=tuple(material),
            )
            return IncidentMutationPlan(
                observation=observation, decision=decision, incident=updated, revision=revision
            )
        if _is_authoritative(features, self._policy):
            updated = Incident(
                incident_id=item.incident_id,
                event_type=item.event_type,
                first_seen_at=item.first_seen_at,
                last_seen_at=max(item.last_seen_at, observed_at),
                identity_keys=item.identity_keys,
                current_facts=item.current_facts,
            )
            revision = IncidentRevision(
                revision_id=f"{item.incident_id}-r{features.message_id:06d}",
                incident_id=item.incident_id,
                observed_at=observed_at,
                source_message_id=features.message_id,
                material_facts=(),
            )
            decision = IncidentDecision(
                kind="authoritative_confirmation",
                incident_id=item.incident_id,
                candidate_ids=candidate_ids,
                reason_codes=("authoritative_source", "no_material_delta"),
                identity_confidence=confidence,
                material_facts=(),
            )
            return IncidentMutationPlan(
                observation=observation, decision=decision, incident=updated, revision=revision
            )
        if confidence < self._policy.duplicate_threshold:
            return self._uncertain(
                observation, candidate_ids, ("below_duplicate_threshold",), confidence
            )
        decision = IncidentDecision(
            kind="duplicate_observation",
            incident_id=item.incident_id,
            candidate_ids=candidate_ids,
            reason_codes=("identity_match", "no_material_delta"),
            identity_confidence=confidence,
            material_facts=(),
        )
        return IncidentMutationPlan(
            observation=observation, decision=decision, incident=None, revision=None
        )

    def _uncertain(
        self,
        observation: Observation,
        candidate_ids: tuple[str, ...],
        reason_codes: tuple[str, ...],
        confidence: float,
    ) -> IncidentMutationPlan:
        decision = IncidentDecision(
            kind="uncertain",
            incident_id=None,
            candidate_ids=candidate_ids,
            reason_codes=reason_codes,
            identity_confidence=confidence,
            material_facts=(),
        )
        return IncidentMutationPlan(
            observation=observation, decision=decision, incident=None, revision=None
        )

    def _new_incident(self, features: ObservationFeatures, observed_at: datetime) -> Incident:
        keys = sorted(
            {
                value.strip()
                for value in (*features.identifiers, *features.actors, *features.malware)
                if value.strip()
            }
        )
        facts = tuple(sorted(features.facts, key=_fact_key))
        return Incident(
            incident_id=f"inc-{features.message_id:06d}",
            event_type=features.event_type,
            first_seen_at=observed_at,
            last_seen_at=observed_at,
            identity_keys=tuple(keys),
            current_facts=facts,
        )
