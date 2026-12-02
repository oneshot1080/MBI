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
- TTL and material-fact policy comes from the matched rule; no taxonomy or
  event type is consulted. A new
  fact with an unknown type fails open to ``uncertain``.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from mbi.configuration.models import DedupPolicy, IncidentPolicyConfig
from mbi.domain.incidents import (
    Incident,
    IncidentDecision,
    IncidentMutationPlan,
    IncidentRevision,
    Observation,
    ObservationFact,
    ObservationFeatures,
    RuleIncidentDecision,
)
from mbi.domain.models import AnalysisPolicy

__all__ = ["IncidentResolver"]

_PURE_CVE_RE = re.compile(r"^CVE-\d{4}-\d+$", re.IGNORECASE)
_VENDOR_ADVISORY_RE = re.compile(
    r"^(?:"
    r"GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}"
    r"|PAN-SA-\d{4}-\d+"
    r"|VMSA-\d{4}-\d+"
    r"|FG-IR-\d{2}-\d+"
    r"|CISCO-SA-[a-z0-9-]+"
    r"|APSB\d{2}-\d+"
    r"|SSSB-\d{4}-\d+"
    r"|ZDI-\d{2}-\d+"
    r"|RUSTSEC-\d{4}-\d+"
    r"|PYSEC-\d{4}-\d+"
    r"|GO-\d{4}-\d+"
    r"|DSA-\d{4}-\d+"
    r"|USN-\d{4}-\d+"
    r"|RHSA-\d{4}:\d+"
    r"|ICSA-\d{2}-\d+-\d+"
    r"|VDE-\d{4}-\d+"
    r"|CPU-[A-Z0-9-]+"
    r"|MSRC-[A-Z0-9-]+"
    r"|ADV-\d{2,4}-[A-Z0-9-]+"
    r"|SA-\d{4}-\d+"
    r"|SEC-\d{4}-\d+"
    r"|(?!CVE-)[A-Z]{2,8}-\d{2,4}-\d+"
    r")$",
    re.IGNORECASE,
)


def _is_non_cve_advisory_id(val: str) -> bool:
    cleaned = val.strip()
    if not cleaned or _is_placeholder_identifier(cleaned):
        return False
    if _PURE_CVE_RE.match(cleaned):
        return False
    return _VENDOR_ADVISORY_RE.match(cleaned) is not None


_CVE_RE = re.compile(
    r"^(?:"
    r"CVE-\d{4}-\d+"
    r"|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}"
    r"|PAN-SA-\d{4}-\d+"
    r"|VMSA-\d{4}-\d+"
    r"|FG-IR-\d{2}-\d+"
    r"|CISCO-SA-[a-z0-9-]+"
    r"|APSB\d{2}-\d+"
    r"|SSSB-\d{4}-\d+"
    r"|ZDI-\d{2}-\d+"
    r"|RUSTSEC-\d{4}-\d+"
    r"|PYSEC-\d{4}-\d+"
    r"|GO-\d{4}-\d+"
    r"|DSA-\d{4}-\d+"
    r"|USN-\d{4}-\d+"
    r"|RHSA-\d{4}:\d+"
    r"|ICSA-\d{2}-\d+-\d+"
    r"|VDE-\d{4}-\d+"
    r")$",
    re.IGNORECASE,
)
_EMBEDDED_STABLE_ID_RE = re.compile(
    r"\b(?:"
    r"CVE-\d{4}-\d{4,7}"
    r"|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}"
    r"|PAN-SA-\d{4}-\d+"
    r"|VMSA-\d{4}-\d+"
    r"|FG-IR-\d{2}-\d+"
    r"|CISCO-SA-[a-z0-9-]+"
    r")\b",
    re.IGNORECASE,
)
_AUTHORITATIVE_ROLES = frozenset({"official", "authoritative", "government"})
_GENERIC_MALWARE_ENTITIES = frozenset({
    "malware", "ransomware", "trojan", "infostealer", "stealer",
    "botnet", "phishing", "virus", "spyware", "backdoor", "rootkit",
    "worm", "c2", "c&c", "card skimmer", "card skimmers",
    "cryptocurrency clipper", "cryptocurrency clippers",
    "crypto clipper", "crypto clippers", "exploit kit", "exploit kits",
})
_UMBRELLA_VENDORS = frozenset({
    "microsoft", "google", "apple", "linux", "apache", "cisco",
    "oracle", "ibm", "adobe", "vmware", "red hat", "canonical",
    "debian", "ubuntu", "amazon", "amazon web services", "aws",
    "php", "f5", "nginx", "atlassian", "broadcom", "palo alto",
    "palo alto networks", "fortinet", "check point", "ivanti",
    "citrix", "cloudflare", "synology", "sap", "salesforce",
    "servicenow", "github", "gitlab", "mozilla", "samsung",
    "qualcomm", "intel", "amd", "nvidia", "docker", "kubernetes",
    "wordpress", "drupal", "joomla", "magento", "openssl", "python",
    "java", "node.js", "nodejs", "ruby", "rust", "go", "android",
    "ios", "windows", ".net", "asp.net", "meta", "anthropic", "openai",
})
_BROAD_IDENTITY_KEYS = frozenset({
    "ai model", "ai models", "ai agent", "ai agents", "cloud",
    "server", "web server", "database", "browser", "365",
    "office 365", "microsoft 365", "active directory", "aws customers",
})
_BROAD_PLATFORM_PRODUCTS = frozenset({
    "android", "macos", "ios", "windows", "windows 10", "windows 11",
    "windows server", "linux", "linux kernel", "ubuntu", "debian",
    "github", "github actions", "gitlab", "npm", "pypi", "nuget",
    "packagist", "rubygems", "wordpress", "chrome", "google chrome",
    "firefox", "safari", "mobile safari", "webkit", "edge", "pan-os",
    "apache http server", "httpd", "nginx", "php", "php-fpm", "openjdk",
    "java se", ".net", ".net framework", "asp.net", "mongoose",
})
_GENERIC_VICTIM_TERMS = frozenset({
    "organisation", "organisations", "organization", "organizations",
    "users", "user", "người dùng", "khách hàng", "customers",
    "developer", "developers", "lập trình viên", "nhà phát triển",
    "doanh nghiệp", "tổ chức", "các tổ chức", "enterprises", "companies",
    "ngân hàng", "các ngân hàng", "bank", "banks", "financial institutions",
    "tổ chức tài chính", "ngành tài chính", "ngành ngân hàng",
    "chính phủ", "cơ quan nhà nước", "government", "government agencies",
    "hạ tầng trọng yếu", "critical infrastructure",
    "người dùng android", "android users", "mobile banking users",
    "vietnam", "việt nam", "asia", "southeast asia", "đông nam á",
    "global organizations", "major global organizations",
})


_BARE_PLATFORM_STANDALONE = frozenset({
    "microsoft", "google", "apple", "linux", "windows", "windows 10", "windows 11",
    "windows server", "android", "ios", "macos", "ubuntu", "debian", "github", "gitlab",
    "aws", "amazon", "amazon web services", "meta", "openai", "anthropic",
    "cloud", "server", "web server", "database", "browser",
    "office 365", "microsoft 365", "active directory",
    "ai model", "ai models", "ai agent", "ai agents",
})
_RELEASE_VERSION_RE = re.compile(r"\b(\d+\.\d+(?:\.\d+)*)\b")


def _is_broad_standalone_vp(value: str) -> bool:
    """Return True only for bare generic OS/platform/giant-ecosystem labels too broad for standalone dedup."""
    collapsed = _collapse_entity(value)
    if not collapsed or len(collapsed) < 3 or collapsed.isdigit():
        return True
    if collapsed in _PLACEHOLDER_ENTITIES or collapsed in _BARE_PLATFORM_STANDALONE:
        return True
    if ";" in collapsed:
        vendor, product = (part.strip() for part in collapsed.split(";", 1))
        if (vendor in _BARE_PLATFORM_STANDALONE or vendor in _PLACEHOLDER_ENTITIES) and (
            not product or product == vendor or product in _PLACEHOLDER_ENTITIES or product in _BARE_PLATFORM_STANDALONE
        ):
            return True
    return False


_BULLETIN_SIGNAL_WORDS = (
    "patch tuesday",
    "security update",
    "security bulletin",
    "security release",
    "critical patch update",
    "bản cập nhật bảo mật",
    "bản vá định kỳ",
    "phát hành bản vá",
    "đợt vá",
    "dự án",
)


def _derive_release_cycle(features: ObservationFeatures, observed_at: datetime | None) -> str | None:
    """Best-effort release_cycle (<product>:<version> or <vendor>:security-update:YYYY-MM) from extracted facts."""
    slug_source = ""
    if features.vendors_products:
        raw_vp = features.vendors_products[0]
        if ";" in raw_vp:
            vendor_part, product_part = (p.strip() for p in raw_vp.split(";", 1))
            slug_source = product_part if product_part and _collapse_entity(product_part) not in _PLACEHOLDER_ENTITIES else vendor_part
        else:
            slug_source = raw_vp.strip()
    slug = re.sub(r"[^a-z0-9]+", "-", slug_source.lower()).strip("-")
    if not slug or len(slug) < 2:
        return None
    texts = [features.summary or ""]
    for fact in features.facts:
        if fact.type.strip().lower() in {"affected_versions", "patch", "affected_product"}:
            texts.append(fact.value)
    combined = " ".join(texts)
    for m in _RELEASE_VERSION_RE.finditer(combined):
        prefix = combined[max(0, m.start() - 12):m.start()].lower()
        if "cvss" in prefix:
            continue
        ver = m.group(1)
        if len(ver.split(".")) >= 2:
            return f"{slug}:{ver}"
    combined_low = combined.lower()
    has_pure_cve = any(_PURE_CVE_RE.match(i.strip()) for i in features.identifiers)
    if (any(sig in combined_low for sig in _BULLETIN_SIGNAL_WORDS) or not has_pure_cve) and (features.summary or "").strip():
        dt = features.event_time or observed_at
        if dt is not None:
            return f"{slug}:security-update:{dt.strftime('%Y-%m')}"
    return None


def _candidate_overlap_score(
    features: ObservationFeatures, incident: Incident, aliases: Mapping[str, str]
) -> int:
    """Count distinct normalized entities shared between features and candidate incident."""
    inc_norm = {_normalize_identifier(k) for k in incident.identity_keys if k and not _is_placeholder_identifier(k)}
    inc_ents = {_normalize_entity(k, aliases) for k in incident.identity_keys if k and not _is_placeholder_identifier(k)}
    obs_norm: set[str] = set()
    for val in features.identifiers:
        if val and not _is_placeholder_identifier(val):
            obs_norm.add(_normalize_identifier(val))
    obs_ents: set[str] = set()
    for val in (
        *features.actors,
        *(m for m in features.malware if _collapse_entity(m) not in _GENERIC_MALWARE_ENTITIES),
        *(v for v in features.victims if not _is_broad_victim(v)),
    ):
        norm = _normalize_entity(val, aliases)
        if norm and norm not in _PLACEHOLDER_ENTITIES:
            obs_ents.add(norm)
    for raw_vp in features.vendors_products:
        if not raw_vp or _is_broad_identity_key(raw_vp):
            continue
        obs_ents.add(_normalize_entity(raw_vp, aliases))
    return len(obs_norm & inc_norm) + len(obs_ents & inc_ents)


_GENERICS_MARKER_END = True  # keeps anchor clean
def _is_broad_victim(value: str) -> bool:
    """Return True when a victim label is too broad to link unrelated intrusion incidents alone."""
    collapsed = _collapse_entity(value)
    if not collapsed or len(collapsed) < 3 or collapsed.isdigit():
        return True
    return (
        collapsed in _PLACEHOLDER_ENTITIES
        or collapsed in _GENERIC_VICTIM_TERMS
        or collapsed in _BROAD_IDENTITY_KEYS
    )
_MAX_WEAK_MERGE_IDENTITY_KEYS = 15
_MAX_ACCUMULATED_NON_STABLE_KEYS = 15
_MAX_WEAK_PRODUCT_MERGE_HOURS = 72.0
_PLACEHOLDER_ENTITIES = frozenset({"chưa rõ", "chua ro", "unknown", "none", "n/a", ""})
_NON_MATERIAL_FACT_TYPES = frozenset({
    "impact", "vulnerability", "vulnerability_impact", "vulnerability_type",
    "vulnerability_description", "security_incident", "security_event",
    "security_update", "incident", "remediation", "mitigation", "recommendation",
    "patch", "patch_status", "technique", "attack_technique", "attack_vector",
    "malware_behavior", "malware_capability", "malicious_capability", "capability",
    "campaign", "campaign_name", "malware_campaign", "supply_chain",
    "supply_chain_compromise", "ios_exploit_kit", "target", "targeting",
    "objective", "affected_products", "affected_versions", "affected_pages",
    "affected_scope", "affected_scale", "affected_entities",
    "affected_victim_count", "affected_organizations_count",
    "data_breach", "data_exposure", "ransomware_claim", "ransomware_attack_claim",
    "law_enforcement_action", "attribution", "content_type", "topic",
    "product_release", "observation", "summary", "description", "details", "technical_detail", "trigger",
})


_MATERIAL_FACT_SYNONYMS: dict[str, frozenset[str]] = {
    "cve": frozenset({"cve", "identifier", "identifiers"}),
    "identifiers": frozenset({"identifiers", "identifier", "cve"}),
    "affected_product": frozenset({"affected_product", "affected_products"}),
    "affected_products": frozenset({"affected_product", "affected_products"}),
    "exploitation": frozenset({"exploitation", "exploitation_status"}),
    "exploitation_status": frozenset({"exploitation", "exploitation_status"}),
    "actors": frozenset({"actors", "actor", "threat_actor", "attribution"}),
    "victims": frozenset({"victims", "victim"}),
    "malware": frozenset({"malware", "malware_family"}),
}


def _expand_material_allowlist(raw_types: tuple[str, ...]) -> set[str]:
    expanded: set[str] = set()
    for entry in raw_types:
        cleaned = entry.strip().lower()
        if not cleaned:
            continue
        expanded.add(cleaned)
        expanded.update(_MATERIAL_FACT_SYNONYMS.get(cleaned, ()))
    return expanded


def _merge_incident_facts(
    existing_facts: tuple[ObservationFact, ...],
    *extra_groups: tuple[ObservationFact, ...] | list[ObservationFact],
) -> tuple[ObservationFact, ...]:
    merged = {
        _fact_key(fact): fact
        for group in (existing_facts, *extra_groups)
        for fact in group
    }
    return tuple(sorted(merged.values(), key=_fact_key))


_PRODUCT_EDITION_NOISE_RE = re.compile(
    r"\b(?:"
    r"v?\d+(?:\.\d+)+(?:[-a-z0-9.]*)?"
    r"|open\s+source|plus|enterprise|community|edition|lts|core|server|client"
    r"|for\s+android|for\s+ios|for\s+mac|for\s+macos|for\s+windows|mac\s+desktop|desktop"
    r"|business|cloud|hosted\s+cloud|products?"
    r")\b",
    re.IGNORECASE,
)
_VICTIM_STOPWORDS = frozenset({
    "các", "những", "tổ", "chức", "doanh", "nghiệp", "công", "ty", "cơ", "quan",
    "người", "dùng", "nhân", "sự", "hệ", "thống", "mạng", "dịch", "vụ", "tại",
    "ở", "trong", "thuộc", "khu", "vực", "ngành", "lĩnh", "the", "and", "in",
    "of", "at", "organizations", "organisations", "entities", "companies", "sector",
    "targets", "victims",
})


def _canonical_product_family(raw: str) -> str:
    """Normalize a product string to its core product family so version/edition paraphrases don't fire false updates."""
    text = raw.split("|", 1)[0].strip()
    vendor = ""
    product = text
    if ";" in text:
        v_part, p_part = (p.strip() for p in text.split(";", 1))
        vendor = _collapse_entity(v_part)
        product = p_part
    cleaned = _PRODUCT_EDITION_NOISE_RE.sub(" ", product)
    cleaned = _collapse_entity(re.sub(r"[^\w\s.\-]", " ", cleaned))
    if vendor and cleaned.startswith(vendor + " ") and vendor in _UMBRELLA_VENDORS:
        cleaned = cleaned[len(vendor) + 1:].strip()
    if not cleaned:
        cleaned = _collapse_entity(product or vendor)
    return cleaned


def _exploitation_level(text: str) -> int:
    """Map exploitation text to a monotonic lifecycle level: 0=none, 1=PoC, 2=in-the-wild, 3=KEV/mass."""
    low = _collapse_entity(text)
    if not low:
        return 0
    if any(
        neg in low
        for neg in (
            "chưa ghi nhận khai thác", "chưa có bằng chứng", "chưa phát hiện khai thác",
            "không có dấu hiệu khai thác", "chưa bị khai thác", "no evidence of exploitation",
            "not exploited", "no known exploitation", "unexploited",
        )
    ):
        return 1 if any(p in low for p in ("poc", "proof of concept", "proof-of-concept", "public exploit")) else 0
    if any(k in low for k in ("cisa kev", "known exploited vulnerabilities", "khai thác diện rộng", "mass exploitation")):
        return 3
    if any(
        k in low
        for k in (
            "đang bị khai thác", "đã bị khai thác", "bị khai thác thực tế",
            "khai thác ngoài thực tế", "khai thác trong thực tế",
            "exploited in the wild", "in-the-wild", "actively exploited", "active exploitation",
        )
    ):
        return 2
    if any(k in low for k in ("poc", "proof of concept", "proof-of-concept", "mã khai thác công khai", "public exploit")):
        return 1
    return 0


def _remediation_level(text: str) -> int:
    """Map patch/remediation text to monotonic level: 0=unpatched, 1=workaround, 2=patch released."""
    low = _collapse_entity(text)
    if not low:
        return 0
    if any(
        unp in low
        for unp in ("chưa có bản vá", "chưa được vá", "unpatched", "no patch", "no fix available", "zero-day chưa được vá")
    ):
        return 0
    if any(
        pat in low
        for pat in (
            "phát hành bản vá", "công bố bản vá", "đã vá", "bản cập nhật bảo mật",
            "khắc phục trong", "patched", "released patch", "security update", "fixed in", "hotfix",
        )
    ):
        return 2
    if any(w in low for w in ("workaround", "giảm thiểu", "mitigation", "vô hiệu hóa tạm thời")):
        return 1
    return 0


def _victim_tokens(text: str) -> set[str]:
    norm = _collapse_entity(re.sub(r"[^\w\s]", " ", text))
    # Normalize common country/sector adjective variants
    norm = norm.replace("saudi arabia", "saudi").replace("y tế", "healthcare").replace("viễn thông", "telecommunications")
    return {tok for tok in norm.split() if len(tok) >= 3 and tok not in _VICTIM_STOPWORDS}


def _synthesize_feature_material_facts(  # noqa: C901
    features: ObservationFeatures,
    item: Incident,
    raw_allowlist: set[str],
    aliases: Mapping[str, str] | None = None,
) -> list[ObservationFact]:
    """Synthesize material facts when top-level feature entities introduce new material values."""
    if not raw_allowlist:
        return []
    alias_map = aliases or {}
    existing_id_norms = {_normalize_identifier(k) for k in item.identity_keys if k}
    existing_entity_norms = {_normalize_entity(k, alias_map) for k in item.identity_keys if k}
    existing_victim_toks: set[str] = set()
    for k in item.identity_keys:
        if k:
            for m in _EMBEDDED_STABLE_ID_RE.findall(k):
                existing_id_norms.add(_normalize_identifier(m))
    for fact in item.current_facts:
        if fact.value:
            existing_id_norms.add(_normalize_identifier(fact.value))
            for m in _EMBEDDED_STABLE_ID_RE.findall(fact.value):
                existing_id_norms.add(_normalize_identifier(m))
            existing_entity_norms.add(_normalize_entity(fact.value, alias_map))
            if fact.type.strip().lower() in {"victim", "victims", "target", "targeting", "target_sector"}:
                existing_victim_toks.update(_victim_tokens(fact.value))
    obs_fact_values = {_normalize_entity(f.value, alias_map) for f in features.facts if f.value}
    synthesized: list[ObservationFact] = []

    if "cve" in raw_allowlist or "identifiers" in raw_allowlist:
        fact_type = "cve" if "cve" in raw_allowlist else "identifiers"
        for raw_id in features.identifiers:
            cleaned = raw_id.strip()
            if (
                not cleaned
                or _is_placeholder_identifier(cleaned)
                or not _is_stable_identifier(_normalize_identifier(cleaned))
            ):
                continue
            norm = _normalize_identifier(cleaned)
            if norm not in existing_id_norms and _normalize_entity(cleaned, alias_map) not in obs_fact_values:
                existing_id_norms.add(norm)
                synthesized.append(
                    ObservationFact(type=fact_type, value=cleaned, claim_status="confirmed", evidence=())
                )

    if "actors" in raw_allowlist:
        for actor in features.actors:
            cleaned = actor.strip()
            norm = _normalize_entity(cleaned, alias_map)
            if (
                not cleaned
                or norm in _PLACEHOLDER_ENTITIES
                or _is_placeholder_identifier(cleaned)
                or _is_broad_identity_key(cleaned)
                or norm in existing_entity_norms
                or norm in obs_fact_values
            ):
                continue
            existing_entity_norms.add(norm)
            synthesized.append(
                ObservationFact(type="actors", value=cleaned, claim_status="confirmed", evidence=())
            )

    if "malware" in raw_allowlist:
        for mal in features.malware:
            cleaned = mal.strip()
            norm = _normalize_entity(cleaned, alias_map)
            if (
                not cleaned
                or norm in _PLACEHOLDER_ENTITIES
                or _collapse_entity(cleaned) in _GENERIC_MALWARE_ENTITIES
                or _is_placeholder_identifier(cleaned)
                or norm in existing_entity_norms
                or norm in obs_fact_values
            ):
                continue
            existing_entity_norms.add(norm)
            synthesized.append(
                ObservationFact(type="malware", value=cleaned, claim_status="confirmed", evidence=())
            )

    if "victims" in raw_allowlist:
        for victim in features.victims:
            cleaned = victim.strip()
            norm = _normalize_entity(cleaned, alias_map)
            v_toks = _victim_tokens(cleaned)
            if (
                not cleaned
                or norm in _PLACEHOLDER_ENTITIES
                or _collapse_entity(cleaned) in _GENERIC_VICTIM_TERMS
                or _is_placeholder_identifier(cleaned)
                or norm in existing_entity_norms
                or norm in obs_fact_values
                or (v_toks and existing_victim_toks and v_toks <= existing_victim_toks)
            ):
                continue
            existing_entity_norms.add(norm)
            existing_victim_toks.update(v_toks)
            synthesized.append(
                ObservationFact(type="victims", value=cleaned, claim_status="confirmed", evidence=())
            )

    return synthesized


def _filter_lifecycle_material_facts(  # noqa: C901
    candidates_material: list[ObservationFact],
    features: ObservationFeatures,
    item: Incident,
    raw_allowlist: set[str],
    aliases: Mapping[str, str],
) -> list[ObservationFact]:
    """Keep only facts that represent genuine lifecycle progression beyond the incident's current state."""
    existing_stable_ids: set[str] = set()
    existing_prod_families: set[str] = set()
    existing_entities: set[str] = set()
    existing_victim_toks: set[str] = set()
    existing_exp_level = 0
    existing_rem_level = 0
    existing_patched_fams: set[str] = set()
    had_explicit_unpatched = False

    for k in item.identity_keys:
        if not k:
            continue
        norm_id = _normalize_identifier(k)
        if _is_stable_identifier(norm_id):
            existing_stable_ids.add(norm_id)
        for m in _EMBEDDED_STABLE_ID_RE.findall(k):
            existing_stable_ids.add(_normalize_identifier(m))
        existing_entities.add(_normalize_entity(k, aliases))
        if ";" in k:
            fam = _canonical_product_family(k)
            if fam:
                existing_prod_families.add(fam)

    for f in item.current_facts:
        ft = f.type.strip().lower()
        fv = f.value or ""
        for m in _EMBEDDED_STABLE_ID_RE.findall(fv):
            existing_stable_ids.add(_normalize_identifier(m))
        existing_entities.add(_normalize_entity(fv, aliases))
        if ft in {"affected_product", "affected_products", "product", "vendors_products"}:
            fam = _canonical_product_family(fv)
            if fam:
                existing_prod_families.add(fam)
        if ft in {"exploitation", "exploitation_status", "vulnerability", "security_incident", "incident"}:
            existing_exp_level = max(existing_exp_level, _exploitation_level(fv))
        if ft in {"patch", "patch_status", "patch_released", "remediation", "security_update", "vulnerability"}:
            rem_lvl = _remediation_level(fv)
            existing_rem_level = max(existing_rem_level, rem_lvl)
            if rem_lvl >= 2:
                pfam = _canonical_product_family(fv)
                if pfam:
                    existing_patched_fams.add(pfam)
                for tok in _collapse_entity(re.sub(r"[^\w\s-]", " ", fv)).split():
                    if len(tok) >= 3:
                        existing_patched_fams.add(tok)
            if any(u in _collapse_entity(fv) for u in ("chưa có bản vá", "chưa được vá", "unpatched", "no patch", "zero-day")):
                had_explicit_unpatched = True
        if ft in {"victim", "victims", "target", "targeting", "target_sector"}:
            existing_victim_toks.update(_victim_tokens(fv))

    kept: list[ObservationFact] = []
    for fact in candidates_material:
        ft = fact.type.strip().lower()
        fv = fact.value.strip()
        if not fv:
            continue
        if ft in {"cve", "identifier", "identifiers"}:
            found_ids = {_normalize_identifier(m) for m in _EMBEDDED_STABLE_ID_RE.findall(fv)}
            if not found_ids and _is_stable_identifier(_normalize_identifier(fv)):
                found_ids = {_normalize_identifier(fv)}
            if not found_ids or found_ids <= existing_stable_ids:
                continue
            existing_stable_ids.update(found_ids)
            kept.append(fact)
        elif ft in {"affected_product", "affected_products"}:
            fam = _canonical_product_family(fv)
            if (
                not fam
                or fam in _PLACEHOLDER_ENTITIES
                or fam in existing_prod_families
                or any(fam == ex or (len(fam) >= 4 and (fam in ex or ex in fam)) for ex in existing_prod_families if len(ex) >= 4)
            ):
                continue
            existing_prod_families.add(fam)
            kept.append(fact)
        elif ft in {"exploitation", "exploitation_status"}:
            lvl = _exploitation_level(fv)
            for exp_item in features.exploitation:
                lvl = max(lvl, _exploitation_level(exp_item))
            if lvl <= existing_exp_level:
                continue
            existing_exp_level = lvl
            kept.append(fact)
        elif ft in {"actors", "actor", "threat_actor", "attribution", "malware", "malware_family"}:
            norm = _normalize_entity(fv, aliases)
            if (
                norm in _PLACEHOLDER_ENTITIES
                or _collapse_entity(fv) in _GENERIC_MALWARE_ENTITIES
                or norm in existing_entities
            ):
                continue
            existing_entities.add(norm)
            kept.append(fact)
        elif ft in {"victims", "victim"}:
            norm = _normalize_entity(fv, aliases)
            v_toks = _victim_tokens(fv)
            if (
                norm in _PLACEHOLDER_ENTITIES
                or _collapse_entity(fv) in _GENERIC_VICTIM_TERMS
                or norm in existing_entities
                or (v_toks and existing_victim_toks and v_toks <= existing_victim_toks)
            ):
                continue
            existing_entities.add(norm)
            existing_victim_toks.update(v_toks)
            kept.append(fact)
        else:
            kept.append(fact)

    # Promote official patch release when (a) an unpatched/exploited vulnerability gets its first patch,
    # or (b) a downstream vendor/product releases its own patch for the first time.
    if "exploitation" in raw_allowlist or "cve" in raw_allowlist:
        obs_prod_tokens: set[str] = set()
        for raw_vp in features.vendors_products:
            fam = _canonical_product_family(raw_vp)
            if fam:
                obs_prod_tokens.add(fam)
            for part in raw_vp.split(";"):
                tok = _collapse_entity(part)
                if len(tok) >= 3:
                    obs_prod_tokens.add(tok)
        for f in features.facts:
            if f.type.strip().lower() in {"patch", "patch_status", "remediation", "security_update"} and _remediation_level(f.value) >= 2:
                first_patch_for_incident = existing_rem_level < 2 and (had_explicit_unpatched or existing_exp_level >= 2)
                new_vendor_patch = bool(
                    obs_prod_tokens
                    and existing_patched_fams
                    and not (obs_prod_tokens & existing_patched_fams)
                    and not any(t in existing_patched_fams for t in _collapse_entity(re.sub(r"[^\w\s-]", " ", f.value)).split() if len(t) >= 4 and t in obs_prod_tokens)
                )
                if first_patch_for_incident or new_vendor_patch:
                    kept.append(
                        ObservationFact(
                            type="patch_released",
                            value=f.value.strip(),
                            claim_status=f.claim_status,
                            evidence=f.evidence,
                        )
                    )
                    break

    return kept


def _is_broad_identity_key(value: str) -> bool:
    """Return True when a key is too generic (umbrella vendor, bare digit, or generic label) to link incidents."""
    collapsed = _collapse_entity(value)
    if not collapsed or len(collapsed) < 3 or collapsed.isdigit():
        return True
    if (
        collapsed in _PLACEHOLDER_ENTITIES
        or collapsed in _GENERIC_MALWARE_ENTITIES
        or collapsed in _UMBRELLA_VENDORS
        or collapsed in _BROAD_IDENTITY_KEYS
    ):
        return True
    if ";" in collapsed:
        vendor, product = (part.strip() for part in collapsed.split(";", 1))
        if vendor in _UMBRELLA_VENDORS and (
            not product
            or product == vendor
            or product in _PLACEHOLDER_ENTITIES
            or product in _BROAD_PLATFORM_PRODUCTS
        ):
            return True
        if product in _BROAD_PLATFORM_PRODUCTS and vendor == product:
            return True
    if collapsed in _BROAD_PLATFORM_PRODUCTS:
        return True
    return False


def _merge_incident_identity_keys(
    existing_keys: tuple[str, ...], features: ObservationFeatures
) -> tuple[str, ...]:
    """Merge new non-placeholder, non-generic identity keys onto existing keys with cardinality guard."""
    existing_norm = {_normalize_identifier(k) for k in existing_keys}
    non_stable_count = sum(1 for k in existing_keys if not _is_stable_identifier(_normalize_identifier(k)))
    extra_keys: list[str] = []
    rule_mapped_values = (
        val
        for mapping in features.identity_by_rule.values()
        for val in mapping.values()
        if isinstance(val, str)
    )
    for raw_key in (
        *features.identifiers,
        *features.actors,
        *(m for m in features.malware if _collapse_entity(m) not in _GENERIC_MALWARE_ENTITIES),
        *(v for v in features.victims if not _is_broad_victim(v)),
        *features.vendors_products,
        *rule_mapped_values,
    ):
        cleaned = raw_key.strip()
        if (
            not cleaned
            or _is_placeholder_identifier(cleaned)
            or _is_broad_identity_key(cleaned)
        ):
            continue
        norm = _normalize_identifier(cleaned)
        if norm in existing_norm:
            continue
        is_stable = _is_stable_identifier(norm)
        if not is_stable:
            if non_stable_count >= _MAX_ACCUMULATED_NON_STABLE_KEYS:
                continue
            non_stable_count += 1
        existing_norm.add(norm)
        extra_keys.append(cleaned)
    return (*existing_keys, *extra_keys) if extra_keys else existing_keys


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


def _ttl_hours(policy: DedupPolicy) -> int | None:
    return None if policy.ttl_hours == "unlimited" else int(policy.ttl_hours)


def _is_authoritative(features: ObservationFeatures, policy: DedupPolicy, source_url: str | None) -> bool:
    del features
    if not source_url:
        return False
    host = (urlparse(source_url).hostname or "").lower().rstrip(".")
    authorities = {source.strip().lower().lstrip(".") for source in policy.authoritative_sources}
    return any(host == authority or host.endswith("." + authority) for authority in authorities)


def _content_hash(features: ObservationFeatures) -> str:
    parts = [
        ",".join(sorted(_normalize_identifier(v) for v in features.identifiers)),
        ",".join(sorted(features.actors)),
        ",".join(sorted(features.malware)),
        ",".join(sorted(features.victims)),
        ",".join(f"{'/'.join(_fact_key(f))}" for f in sorted(features.facts, key=_fact_key)),
        ",".join(
            f"{rule}:{key}:{value}"
            for rule, values in sorted(features.identity_by_rule.items())
            for key, value in sorted(values.items())
        ),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _is_placeholder_identifier(val: str) -> bool:
    normalized = _normalize_identifier(val)
    if not normalized or normalized in {"CHƯA RÕ", "CHUA RO", "UNKNOWN", "NONE", "N/A"}:
        return True
    if re.match(r"^CVE-(?:\d{4}|XXXX)-(?:X+|0{4,}|(\d)\1{4,})$", normalized, re.IGNORECASE):
        return True
    return False


def _identity_confidence(  # noqa: C901
    features: ObservationFeatures,
    incident: Incident,
    aliases: Mapping[str, str],
    observed_at: datetime | None = None,
) -> tuple[float, bool]:
    """Return (confidence, has_stable_overlap) for one candidate."""
    mapped = features.identity_by_rule.get(features.matched_rule_ids[0], {}) if features.matched_rule_ids else {}
    raw_feature_ids = [
        v
        for v in (
            *features.identifiers,
            *(m for m in features.malware if _collapse_entity(m) not in _GENERIC_MALWARE_ENTITIES),
            *mapped.values(),
        )
        if v and not _is_placeholder_identifier(v)
    ]
    feature_all_ids = {_normalize_identifier(v) for v in raw_feature_ids}

    # 1. Exact stable identifier (CVE / GHSA / Vendor Advisory ID) overlap always wins,
    #    except when a historical bloated black-hole incident (>15 keys and >=4 mixed CVEs)
    #    only matches on a secondary contaminated CVE rather than its primary original CVEs.
    feature_stable = {v for v in feature_all_ids if _is_stable_identifier(v)}
    incident_stable_ordered = [
        _normalize_identifier(v)
        for v in incident.identity_keys
        if v and not _is_placeholder_identifier(v) and _is_stable_identifier(_normalize_identifier(v))
    ]
    incident_stable = set(incident_stable_ordered)
    if feature_stable & incident_stable:
        if len(incident.identity_keys) > _MAX_WEAK_MERGE_IDENTITY_KEYS and len(incident_stable) >= 4:
            primary_stable = set(incident_stable_ordered[:2])
            if not (feature_stable & primary_stable):
                return (0.0, False)
        return (1.0, True)

    # 2. Black-hole circuit breaker: bloated incidents (>15 identity keys) may ONLY merge on exact CVE/GHSA.
    if len(incident.identity_keys) > _MAX_WEAK_MERGE_IDENTITY_KEYS:
        return (0.0, False)

    # 3. CVE-disjointness guard: two observations with completely disjoint CVEs/Advisories must never
    #    merge on shared vendor/product tokens alone.
    has_disjoint_cves = bool(feature_stable and incident_stable and feature_stable.isdisjoint(incident_stable))

    age_hours = 0.0
    if observed_at is not None:
        age_hours = abs((observed_at - incident.last_seen_at).total_seconds()) / 3600.0

    # Primary malware conflict guard: if the article centers on a new primary malware family
    # (e.g. "Bazuka là framework mã độc...") while the candidate incident is anchored on a different
    # malware ("ArcticRAT"), do not merge on a secondary comparative mention.
    non_generic_malware = [
        _normalize_entity(m, aliases)
        for m in features.malware
        if _normalize_entity(m, aliases) not in _PLACEHOLDER_ENTITIES
        and _collapse_entity(m) not in _GENERIC_MALWARE_ENTITIES
    ]
    incident_entities = {
        _normalize_entity(v, aliases)
        for v in incident.identity_keys
        if v and not _is_broad_identity_key(v)
    }
    primary_malware_conflict = False
    if len(non_generic_malware) >= 2 and non_generic_malware[0] not in incident_entities:
        summary_low = _collapse_entity(features.summary or "")
        if summary_low.startswith(non_generic_malware[0]):
            primary_malware_conflict = True

    # 4. Specific non-stable exact identifier overlap (malware family, campaign ID, specific product).
    if not has_disjoint_cves and not primary_malware_conflict:
        feature_specific_ids = {
            _normalize_identifier(v)
            for v in raw_feature_ids
            if not _is_broad_identity_key(v) and ";" not in v
        }
        incident_specific_ids = {
            _normalize_identifier(v)
            for v in incident.identity_keys
            if v and not _is_placeholder_identifier(v) and not _is_broad_identity_key(v) and ";" not in v
        }
        # Also match normalized aliases (e.g. COLDRIVER == Cold Relic, Atomic macOS Stealer == AMOS)
        feature_specific_entities = {
            _normalize_entity(v, aliases)
            for v in (*features.actors, *non_generic_malware)
            if _normalize_entity(v, aliases) not in _PLACEHOLDER_ENTITIES
            and not _is_broad_identity_key(v)
        }
        if (feature_specific_ids & incident_specific_ids) or (feature_specific_entities & incident_entities):
            # Require recency (<= 7 days) unless primary malware/actor matches directly
            if age_hours <= 168.0 or (feature_specific_entities & incident_entities):
                return (0.99, False)

    # 5. Weak Vendor;Product fallback: strictly capped to <= 72h and never on broad OS/ecosystem platforms.
    if not has_disjoint_cves and not primary_malware_conflict and age_hours <= _MAX_WEAK_PRODUCT_MERGE_HOURS:
        feature_vp_pairs = [
            (_normalize_entity(vendor, aliases), _normalize_entity(product, aliases))
            for raw in (*features.vendors_products, mapped.get("vendors_products", ""))
            if ";" in raw and not _is_broad_identity_key(raw)
            for vendor, product in (raw.split(";", 1),)
        ]
        incident_vp_pairs = [
            (_normalize_entity(vendor, aliases), _normalize_entity(product, aliases))
            for raw in incident.identity_keys
            if ";" in raw and not _is_broad_identity_key(raw)
            for vendor, product in (raw.split(";", 1),)
        ]
        for vendor_norm, product_norm in feature_vp_pairs:
            if (
                vendor_norm in _PLACEHOLDER_ENTITIES
                or len(vendor_norm) < 3
                or product_norm in _BROAD_PLATFORM_PRODUCTS
            ):
                continue
            is_umbrella = vendor_norm in _UMBRELLA_VENDORS
            for inc_vendor_norm, inc_product_norm in incident_vp_pairs:
                if vendor_norm != inc_vendor_norm or inc_product_norm in _BROAD_PLATFORM_PRODUCTS:
                    continue
                if is_umbrella:
                    if (
                        product_norm
                        and inc_product_norm
                        and product_norm != vendor_norm
                        and inc_product_norm != inc_vendor_norm
                        and (product_norm in inc_product_norm or inc_product_norm in product_norm)
                    ):
                        return (0.98, False)
                else:
                    return (0.98, False)

    malware = set(non_generic_malware)
    actors = {
        _normalize_entity(v, aliases)
        for v in features.actors
        if _normalize_entity(v, aliases) not in _PLACEHOLDER_ENTITIES
        and not _is_broad_identity_key(v)
    }
    victims = {
        _normalize_entity(v, aliases)
        for v in features.victims
        if _normalize_entity(v, aliases) not in _PLACEHOLDER_ENTITIES
        and not _is_broad_victim(v)
    }
    vendors = {
        _normalize_entity(v, aliases)
        for v in features.vendors_products
        if _normalize_entity(v, aliases) not in _PLACEHOLDER_ENTITIES
        and not _is_broad_identity_key(v)
    }
    vp_pair_hit = False
    if not has_disjoint_cves and not primary_malware_conflict:
        feat_vps = [
            (_normalize_entity(vendor, aliases), _normalize_entity(product, aliases))
            for raw in (*features.vendors_products, mapped.get("vendors_products", ""))
            if ";" in raw and not _is_broad_identity_key(raw)
            for vendor, product in (raw.split(";", 1),)
        ]
        inc_vps = [
            (_normalize_entity(vendor, aliases), _normalize_entity(product, aliases))
            for raw in incident.identity_keys
            if ";" in raw and not _is_broad_identity_key(raw)
            for vendor, product in (raw.split(";", 1),)
        ]
        vp_pair_hit = any(
            vn == ivn and vn not in _UMBRELLA_VENDORS and vn not in _PLACEHOLDER_ENTITIES
            for vn, pn in feat_vps
            for ivn, ipn in inc_vps
        ) or any(
            vn == ivn and pn and ipn and pn != vn and ipn != ivn and (pn in ipn or ipn in pn)
            for vn, pn in feat_vps
            for ivn, ipn in inc_vps
        )
    if not primary_malware_conflict and malware and (malware & incident_entities):
        return (0.97, False)
    actor_hit = bool(actors and (actors & incident_entities))
    specific_victim_hit = bool(victims and (victims & incident_entities))
    vendor_hit = bool(vendors and (vendors & incident_entities))
    if not has_disjoint_cves and not primary_malware_conflict:
        if specific_victim_hit and actor_hit and age_hours <= 336.0:
            return (0.99, False)
        if specific_victim_hit and age_hours <= 336.0:
            return (0.97, False)
        if actor_hit and (vendor_hit or vp_pair_hit) and age_hours <= 168.0:
            return (0.96, False)
    return (0.0, False)


def _within_ttl(incident: Incident, observed_at: datetime, ttl_hours: int | None) -> bool:
    if ttl_hours is None:
        return True
    delta_seconds = (observed_at - incident.last_seen_at).total_seconds()
    if observed_at < incident.first_seen_at:
        return False
    return delta_seconds <= float(ttl_hours) * 3600.0


def _as_sequence(value: object) -> tuple[Any, ...]:
    """Return a JSON payload as a tuple so callers can iterate it safely."""
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return ()


def _as_str_tuple(value: object) -> tuple[str, ...]:
    return tuple(str(item) for item in _as_sequence(value))


class IncidentResolver:
    """Pure deterministic resolver; policy enters through the constructor."""

    def __init__(
        self,
        policy: IncidentPolicyConfig,
        rule_policies: Mapping[str, DedupPolicy] | None = None,
        policy_hash: str = "",
        exclusive_rules: frozenset[str] = frozenset(),
    ) -> None:
        self._policy = policy
        self._rule_policies = dict(rule_policies or {})
        self._policy_hash = policy_hash
        self._exclusive_rules = exclusive_rules

    def for_snapshot(self, snapshot: AnalysisPolicy | None) -> "IncidentResolver":
        """Create the resolver view for one immutable analysis snapshot."""
        if snapshot is None:
            return self
        rule_policies: dict[str, DedupPolicy] = {}
        for rule in snapshot.rules:
            dedup = rule.dedup
            key_groups = tuple(
                tuple(str(item) for item in group)
                for group in _as_sequence(dedup.get("identity_key_groups"))
                if group
            )
            secondary_ttl = dedup.get("secondary_ttl_hours")
            ttl_hours = dedup.get("ttl_hours", "unlimited")
            rule_policies[rule.id] = DedupPolicy(
                enabled=bool(dedup.get("enabled", False)),
                ttl_hours=ttl_hours if isinstance(ttl_hours, (str, int)) else "unlimited",
                identity_fields=_as_str_tuple(dedup.get("identity_fields")),
                material_fact_types=_as_str_tuple(dedup.get("material_fact_types")),
                authoritative_sources=_as_str_tuple(dedup.get("authoritative_sources")),
                identity_key_groups=key_groups,
                secondary_ttl_hours=int(secondary_ttl) if isinstance(secondary_ttl, (int, str)) else None,
            )
        return IncidentResolver(
            self._policy,
            rule_policies,
            snapshot.rules_hash,
            frozenset(rule.id for rule in snapshot.rules if rule.exclusive and rule.attention == "focus"),
        )

    def identity_fields(self, rule_id: str) -> tuple[str, ...]:
        return self._rule_policies.get(rule_id, DedupPolicy(False, "unlimited", (), (), ())).all_identity_fields()

    def identity_key_groups(self, rule_id: str) -> tuple[tuple[str, ...], ...]:
        return self._rule_policies.get(rule_id, DedupPolicy(False, "unlimited", (), (), ())).effective_key_groups()

    def populate_rule_identities(  # noqa: C901
        self, features: ObservationFeatures, *, observed_at: datetime | None = None
    ) -> ObservationFeatures:
        """Backfill missing per-rule identity fields from top-level observation features."""
        if not features.matched_rule_ids:
            return features
        updated_ibr = dict(features.identity_by_rule)
        changed = False
        for rule_id in dict.fromkeys(features.matched_rule_ids):
            rule_policy = (
                self._rule_policies.get(rule_id)
                or next(iter(self._rule_policies.values()), DedupPolicy(False, "unlimited", (), (), ()))
            )
            if not rule_policy.enabled:
                continue
            mapped = dict(updated_ibr.get(rule_id, {}))
            for field in rule_policy.all_identity_fields():
                if not str(mapped.get(field, "")).strip():
                    if field == "identifiers" and features.identifiers:
                        mapped[field] = features.identifiers[0]
                    elif field == "advisory_id" and features.identifiers:
                        adv = next((ident for ident in features.identifiers if _is_non_cve_advisory_id(ident)), None)
                        if adv is not None:
                            mapped[field] = adv
                    elif field == "malware" and features.malware:
                        mapped[field] = features.malware[0]
                    elif field == "actors" and features.actors:
                        mapped[field] = features.actors[0]
                    elif field == "victims" and features.victims:
                        concrete_victim = next((v for v in features.victims if not _is_broad_victim(v)), None)
                        if concrete_victim is not None:
                            mapped[field] = concrete_victim
                    elif field == "vendors_products" and features.vendors_products:
                        specific_vp = next(
                            (vp for vp in features.vendors_products if not _is_broad_standalone_vp(vp)),
                            features.vendors_products[0],
                        )
                        mapped[field] = specific_vp
                    elif field == "vendor" and features.vendors_products:
                        raw_vp = features.vendors_products[0]
                        vendor_name = raw_vp.split(";", 1)[0].strip() if ";" in raw_vp else raw_vp.strip()
                        if vendor_name:
                            mapped[field] = vendor_name
            if (
                "release_cycle" in rule_policy.all_identity_fields()
                and not str(mapped.get("release_cycle", "")).strip()
                and not _is_non_cve_advisory_id(str(mapped.get("advisory_id", "")))
            ):
                derived_rc = _derive_release_cycle(features, observed_at)
                if derived_rc is not None:
                    mapped["release_cycle"] = derived_rc
            if (
                not rule_policy.identity_key_groups
                and "identifiers" in rule_policy.identity_fields
                and not str(mapped.get("identifiers", "")).strip()
                and features.vendors_products
            ):
                mapped["identifiers"] = "Chưa rõ"
            if (
                not rule_policy.identity_key_groups
                and "malware" in rule_policy.identity_fields
                and not str(mapped.get("malware", "")).strip()
            ):
                mapped["malware"] = "Chưa rõ"
            if mapped != updated_ibr.get(rule_id, {}):
                updated_ibr[rule_id] = mapped
                changed = True
        if not changed:
            return features
        return replace(features, identity_by_rule=updated_ibr)

    def resolve_rules(
        self,
        features: ObservationFeatures,
        candidates_by_rule: Mapping[str, tuple[Incident, ...]],
        observed_at: datetime,
        source_url: str | None = None,
    ) -> tuple[IncidentMutationPlan, ...]:
        """Resolve each matched rule independently unless an exclusive focus rule owns it."""
        rule_ids = tuple(dict.fromkeys(features.matched_rule_ids))
        owner = next((rule_id for rule_id in rule_ids if rule_id in self._exclusive_rules), None)
        if owner is not None:
            plan = self.resolve(
                replace(features, matched_rule_ids=(owner,)),
                candidates_by_rule.get(owner, ()),
                observed_at,
                source_url,
            )
            non_exclusive = tuple(rule_id for rule_id in rule_ids if rule_id not in self._exclusive_rules)
            if (
                plan.decision.kind == "uncertain"
                and "missing_identity" in plan.decision.reason_codes
                and non_exclusive
            ):
                fallback_plans = self.resolve_rules(
                    replace(features, matched_rule_ids=non_exclusive),
                    candidates_by_rule,
                    observed_at,
                    source_url,
                )
                resolved_idx = next(
                    (idx for idx, item in enumerate(fallback_plans) if item.decision.kind != "uncertain"),
                    None,
                )
                if resolved_idx is not None:
                    resolved = fallback_plans[resolved_idx]
                    updated_ibr = dict(features.identity_by_rule)
                    updated_ibr.pop(owner, None)
                    updated = replace(
                        resolved,
                        observation=replace(
                            resolved.observation,
                            features=replace(
                                resolved.observation.features,
                                matched_rule_ids=non_exclusive,
                                identity_by_rule={
                                    **{k: v for k, v in updated_ibr.items() if k in non_exclusive},
                                    **resolved.observation.features.identity_by_rule,
                                },
                            ),
                        ),
                    )
                    return (
                        *fallback_plans[:resolved_idx],
                        updated,
                        *fallback_plans[resolved_idx + 1:],
                    )
            decisions = tuple(
                replace(item, rule_id=rule_id)
                for rule_id in rule_ids
                for item in plan.rule_decisions
            )
            merged_features = replace(
                features,
                identity_by_rule={
                    **features.identity_by_rule,
                    **plan.observation.features.identity_by_rule,
                },
            )
            return (replace(
                plan,
                observation=replace(plan.observation, features=merged_features),
                rule_decisions=decisions,
            ),)
        plans = tuple(
            self.resolve(
                replace(features, matched_rule_ids=(rule_id,)),
                candidates_by_rule.get(rule_id, ()),
                observed_at,
                source_url,
            )
            for rule_id in rule_ids
        )
        rank: dict[str, float] = {
            "uncertain": 0.0,
            "new_incident": 1.0,
            "duplicate_observation": 2.0,
            "authoritative_confirmation": 3.0,
            "material_update": 4.0,
        }

        def _plan_score(item: IncidentMutationPlan) -> tuple[float, float]:
            base = rank[item.decision.kind]
            if (
                item.decision.kind == "uncertain"
                and item.decision.candidate_ids
                and item.decision.identity_confidence >= self._policy.identity_threshold
            ):
                base = 1.5
            return (base, item.decision.identity_confidence)

        selected = max(plans, key=_plan_score)
        target_inc_id = selected.decision.incident_id
        same_target_plans = [
            p for p in plans
            if target_inc_id is not None and p.decision.incident_id == target_inc_id
        ]
        merged_material_facts = tuple(
            sorted(
                {
                    _fact_key(fact): fact
                    for p in same_target_plans
                    for fact in p.decision.material_facts
                }.values(),
                key=_fact_key,
            )
        )
        merged_incident = selected.incident
        if merged_incident is not None and len(same_target_plans) > 1:
            all_fact_groups = [
                p.incident.current_facts for p in same_target_plans if p.incident is not None
            ]
            combined_keys = list(merged_incident.identity_keys)
            seen_key_norms = {_normalize_identifier(k) for k in combined_keys}
            for p in same_target_plans:
                if p.incident is not None:
                    for k in p.incident.identity_keys:
                        norm = _normalize_identifier(k)
                        if norm not in seen_key_norms:
                            seen_key_norms.add(norm)
                            combined_keys.append(k)
            merged_incident = replace(
                merged_incident,
                identity_keys=tuple(combined_keys),
                current_facts=_merge_incident_facts(merged_incident.current_facts, *all_fact_groups),
            )
        merged_revision = selected.revision
        if merged_revision is not None and merged_material_facts:
            merged_revision = replace(merged_revision, material_facts=merged_material_facts)
        decision = replace(
            selected.decision,
            candidate_ids=tuple(sorted({candidate_id for item in plans for candidate_id in item.decision.candidate_ids})),
            material_facts=merged_material_facts or selected.decision.material_facts,
        )
        decisions = tuple(
            RuleIncidentDecision(
                rule_id=rule_id,
                incident_id=decision.incident_id,
                kind=decision.kind,
                reason_codes=decision.reason_codes,
                observed_at=observed_at,
                policy_hash=self._policy_hash,
            )
            for rule_id in rule_ids
        )
        merged_identity = {
            k: v
            for p in plans
            for k, v in p.observation.features.identity_by_rule.items()
        }
        combined_features = replace(
            features,
            identity_by_rule={**features.identity_by_rule, **merged_identity},
        )
        return (replace(
            selected,
            observation=replace(selected.observation, features=combined_features),
            decision=decision,
            incident=merged_incident,
            revision=merged_revision,
            rule_decisions=decisions,
        ),)

    def resolve(
        self,
        features: ObservationFeatures,
        candidates: tuple[Incident, ...],
        observed_at: datetime,
        source_url: str | None = None,
    ) -> IncidentMutationPlan:
        plan = self._resolve_one(features, candidates, observed_at, source_url)
        if not features.matched_rule_ids:
            return plan
        rule_id = features.matched_rule_ids[0]
        return replace(
            plan,
            rule_decisions=(RuleIncidentDecision(
                rule_id=rule_id,
                incident_id=plan.decision.incident_id,
                kind=plan.decision.kind,
                reason_codes=plan.decision.reason_codes,
                observed_at=observed_at,
                policy_hash=self._policy_hash,
            ),),
        )

    def _resolve_one(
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
        first_rule = features.matched_rule_ids[0] if features.matched_rule_ids else None
        rule_policy = (
            self._rule_policies.get(first_rule)
            if first_rule is not None
            else None
        ) or next(iter(self._rule_policies.values()), DedupPolicy(False, "unlimited", (), (), ()))
        matched_group_idx: int = 0
        key_groups = rule_policy.effective_key_groups()
        if rule_policy.enabled and features.matched_rule_ids:
            updated_features = self.populate_rule_identities(features, observed_at=observed_at)
            if updated_features is not features:
                features = updated_features
                observation = replace(observation, features=features)
            rule_id = features.matched_rule_ids[0]
            mapped = dict(features.identity_by_rule.get(rule_id, {}))
            found_idx = _satisfied_identity_group_index(mapped, rule_policy)
            if found_idx is None:
                return self._uncertain(observation, candidate_ids, ("missing_identity",), 0.0)
            matched_group_idx = found_idx
        if not ordered:
            incident = self._new_incident(features, observed_at)
            decision = IncidentDecision(
                kind="new_incident",
                incident_id=incident.incident_id,
                candidate_ids=(),
                reason_codes=("no_rule_history" if not rule_policy.enabled else "no_candidate",),
                identity_confidence=0.0,
                material_facts=(),
            )
            return IncidentMutationPlan(
                observation=observation, decision=decision, incident=incident, revision=None
            )

        scored = [
            (item, *_identity_confidence(features, item, self._policy.entity_aliases, observed_at))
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

        eligible: list[tuple[Incident, float]] = []
        expired: list[tuple[Incident, float]] = []
        matched_group = key_groups[matched_group_idx] if matched_group_idx < len(key_groups) else ()
        for item, conf, stable in matched:
            use_secondary_ttl = (
                rule_policy.secondary_ttl_hours is not None
                and not stable
                and (
                    matched_group_idx > 0
                    or "release_cycle" in matched_group
                    or (matched_group == ("identifiers",) and conf < 0.99)
                )
            )
            ttl = rule_policy.secondary_ttl_hours if use_secondary_ttl else _ttl_hours(rule_policy)
            if _within_ttl(item, observed_at, ttl):
                eligible.append((item, conf))
            else:
                expired.append((item, conf))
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
            ranked = [
                (
                    conf,
                    _candidate_overlap_score(features, item, self._policy.entity_aliases),
                    item.last_seen_at,
                    item,
                )
                for item, conf in eligible
            ]
            ranked.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
            if (ranked[0][0], ranked[0][1]) > (ranked[1][0], ranked[1][1]):
                item, confidence = ranked[0][3], ranked[0][0]
            else:
                best = ranked[0][0]
                return self._uncertain(observation, candidate_ids, ("multiple_candidates",), best)
        else:
            item, confidence = eligible[0]

        return self._decide_single(
            observation, features, item, confidence, candidate_ids, observed_at, rule_policy
        )

    def _decide_single(
        self,
        observation: Observation,
        features: ObservationFeatures,
        item: Incident,
        confidence: float,
        candidate_ids: tuple[str, ...],
        observed_at: datetime,
        rule_policy: DedupPolicy,
    ) -> IncidentMutationPlan:
        if not rule_policy.enabled:
            return self._uncertain(observation, candidate_ids, ("dedup_disabled",), confidence)
        raw_allowlist = {entry.strip().lower() for entry in rule_policy.material_fact_types if entry.strip()}
        allowlist = _expand_material_allowlist(rule_policy.material_fact_types)
        existing = {_fact_key(fact) for fact in item.current_facts}
        new_facts = [fact for fact in features.facts if _fact_key(fact) not in existing]
        if not allowlist:
            unknown = []
            material = []
        else:
            unknown = [
                fact for fact in new_facts
                if fact.type.strip().lower() not in allowlist
                and fact.type.strip().lower() not in _NON_MATERIAL_FACT_TYPES
            ]
            synthesized_material = _synthesize_feature_material_facts(
                features, item, raw_allowlist, self._policy.entity_aliases
            )
            raw_material = [
                *(fact for fact in new_facts if fact.type.strip().lower() in allowlist),
                *synthesized_material,
            ]
            filtered_material = _filter_lifecycle_material_facts(
                raw_material, features, item, raw_allowlist, self._policy.entity_aliases
            )
            material = sorted(
                {_fact_key(fact): fact for fact in filtered_material}.values(),
                key=_fact_key,
            )
        if unknown and not material:
            return self._uncertain(observation, candidate_ids, ("unknown_fact_type",), confidence)
        if material:
            merged_facts = _merge_incident_facts(item.current_facts, new_facts, material)
            updated = Incident(
                incident_id=item.incident_id,
                first_seen_at=item.first_seen_at,
                last_seen_at=max(item.last_seen_at, observed_at),
                identity_keys=_merge_incident_identity_keys(item.identity_keys, features),
                current_facts=merged_facts,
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
        if _is_authoritative(features, rule_policy, observation.canonical_url):
            updated = Incident(
                incident_id=item.incident_id,
                first_seen_at=item.first_seen_at,
                last_seen_at=max(item.last_seen_at, observed_at),
                identity_keys=_merge_incident_identity_keys(item.identity_keys, features),
                current_facts=_merge_incident_facts(item.current_facts, new_facts),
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
            observation=observation,
            decision=decision,
            incident=replace(
                item,
                last_seen_at=max(item.last_seen_at, observed_at),
                identity_keys=_merge_incident_identity_keys(item.identity_keys, features),
                current_facts=_merge_incident_facts(item.current_facts, new_facts),
            ),
            revision=None,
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
        raw_values = [
            value.strip()
            for value in (
                *features.identifiers,
                *features.actors,
                *features.malware,
                *(v for v in features.victims if not _is_broad_victim(v)),
                *features.vendors_products,
                *(val for values in features.identity_by_rule.values() for val in values.values()),
            )
            if isinstance(value, str) and value.strip() and not _is_placeholder_identifier(value)
        ]
        specific_keys = sorted({v for v in raw_values if not _is_broad_identity_key(v)})
        keys = specific_keys if specific_keys else sorted(set(raw_values))
        facts = tuple(sorted(features.facts, key=_fact_key))
        prefix = getattr(self._policy, "incident_id_prefix", "inc") or "inc"
        return Incident(
            incident_id=f"{prefix}-{features.message_id:06d}",
            first_seen_at=observed_at,
            last_seen_at=observed_at,
            identity_keys=tuple(keys),
            current_facts=facts,
        )


def _satisfied_identity_group_index(
    mapped: Mapping[str, str], rule_policy: DedupPolicy
) -> int | None:
    """Return index of first satisfied identity field group, or None."""
    key_groups = rule_policy.effective_key_groups()
    if not key_groups:
        return 0
    tiered = bool(rule_policy.identity_key_groups)
    for idx, group in enumerate(key_groups):
        ok = True
        for field in group:
            raw = str(mapped.get(field, "")).strip()
            if not raw:
                ok = False
                break
            if tiered and _is_placeholder_identifier(raw):
                ok = False
                break
            if tiered and field == "advisory_id" and _PURE_CVE_RE.match(raw):
                ok = False
                break
            if group == ("victims",) and _is_broad_victim(raw):
                ok = False
                break
            if tiered and group == ("vendors_products",) and _is_broad_standalone_vp(raw):
                ok = False
                break
            if tiered and group == ("actors",) and _is_broad_identity_key(raw):
                ok = False
                break
        if ok:
            return idx
    return None
