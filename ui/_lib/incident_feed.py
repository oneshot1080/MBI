"""Incident feed and source visualization for MTI admin console."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ui._lib.config_bundle import resolve_profile_database, resolve_state_dir

_DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "production.toml"


@dataclass(frozen=True, slots=True)
class IncidentCard:
    """Read-only presentation model for an incident and its origin."""

    incident_id: str
    matched_rules: tuple[dict[str, str], ...]
    severity: str
    first_seen_at: str
    last_seen_at: str
    observation_count: int
    revision_count: int
    threat_actor: str | None
    targets: tuple[str, ...]
    cves: tuple[str, ...]
    affected_products: tuple[str, ...]
    evidence_summary: tuple[str, ...]
    source_message_id: int | None
    source_url: str | None
    summary: str = ""
    legacy_rule_trace_missing: bool = False
    profile_data: dict[str, Any] | None = None
    malware: tuple[str, ...] = ()


def format_source_url(
    channel: str | None,
    message_id: int | None,
    canonical_url: str | None = None,
) -> str | None:
    """Build a direct clickable URL to the origin message if possible."""
    if canonical_url and canonical_url.strip():
        return canonical_url.strip()
    if message_id is None:
        return None
    if not channel or not channel.strip():
        return None

    ch = channel.strip()
    # Already a full URL
    if ch.startswith("https://t.me/"):
        return f"{ch.rstrip('/')}/{message_id}"
    # @channel_name or channel_name
    if ch.startswith("@"):
        return f"https://t.me/{ch[1:]}/{message_id}"
    # Numeric channel ID with -100 prefix (e.g. -1001234567890)
    if ch.startswith("-100"):
        return f"https://t.me/c/{ch[4:]}/{message_id}"
    # Numeric channel ID without -100
    if ch.isdigit():
        return f"https://t.me/c/{ch}/{message_id}"
    # Alphanumeric username without @
    return f"https://t.me/{ch}/{message_id}"


def _derive_severity(_label: str, facts: list[dict[str, Any]]) -> str:
    """Derive severity badge based on facts and event classification."""
    has_critical = False
    has_high = False

    ev_lower = _label.lower()
    if any(
        k in ev_lower
        for k in (
            "rce",
            "critical",
            "zero-day",
            "root",
            "bypass",
            "outage",
            "gián đoạn",
            "ngừng trệ",
            "đình trệ",
        )
    ):
        return "CRITICAL"

    for fact in facts:
        val = str(fact.get("value", "")).lower()
        fact_type = str(fact.get("type", "")).lower()
        if "cvss" in fact_type or "cvss" in val:
            try:
                parts = val.replace(":", " ").replace("/", " ").split()
                for p in parts:
                    try:
                        score = float(p)
                        if score >= 9.0:
                            return "CRITICAL"
                        if score >= 7.0:
                            has_high = True
                    except ValueError:
                        pass
            except Exception:
                pass
        if any(
            k in val
            for k in (
                "rce",
                "remote code execution",
                "critical",
                "elevation of privilege",
                "outage",
                "sập hệ thống",
                "mất kết nối",
            )
        ):
            has_critical = True
        elif any(
            k in val
            for k in (
                "high",
                "exploit in the wild",
                "active exploitation",
                "lỗi chuyển tiền",
                "treo app",
            )
        ):
            has_high = True

    if has_critical:
        return "CRITICAL"
    if has_high or any(k in ev_lower for k in ("vulnerability", "malware", "high", "sự cố", "lỗi")):
        return "HIGH"
    return "MEDIUM"


def _parse_facts_payload(facts_raw: str) -> list[dict[str, Any]]:
    if not facts_raw:
        return []
    try:
        parsed = json.loads(facts_raw)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


_CVE_REGEX = re.compile(r"\b(?:CVE-\d{4}-\d{4,7}|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4})\b", re.IGNORECASE)

_PRODUCT_FACT_TYPES = (
    "product",
    "vendor",
    "platform",
    "banking_service",
    "service",
    "dịch vụ",
    "hệ thống",
    "affected_product",
    "affected_products",
    "affected_system",
    "affected_systems",
    "software",
    "technology",
    "app",
    "application",
    "target_product",
    "vendors_products",
    "vendor_product",
    "affected_service",
    "package",
    "component",
    "module",
)

_TARGET_FACT_TYPES = (
    "target",
    "victim",
    "sector",
    "channel",
    "kênh",
    "organization",
    "company",
    "institution",
    "affected_organization",
)

_THREAT_ACTOR_FACT_TYPES = (
    "threat_actor",
    "actor",
    "attacker",
    "group",
    "apt",
    "ransomware_group",
)

_MALWARE_FACT_TYPES = (
    "malware",
    "malware_family",
    "trojan",
    "stealer",
    "infostealer",
    "ransomware",
    "backdoor",
    "loader",
    "botnet",
    "wiper",
    "rat",
    "rootkit",
    "dropper",
    "spyware",
    "implant",
)


def _scan_cves(text: str, add_cve_fn: Any) -> None:
    for match in _CVE_REGEX.findall(text):
        add_cve_fn(match)


def _is_invalid_product_name(val: str) -> bool:
    v_low = val.lower().strip()
    if any(phrase in v_low for phrase in (
        "listed as", "alongside", "affected references", "reference alongside",
        "referred to", "reported as", "vulnerability in", "allows remote",
        "flaws in", "critical infrastructure", "affected:", "affects:",
        "preliminary", "investigation", "published by", "reported by",
    )):
        return True
    words = val.split()
    if len(words) > 5 and any(w in v_low for w in ("and", "with", "for", "from", "that", "this", "or", "in")):
        return True
    return False


def _extract_from_features(
    features_list: list[dict[str, Any]],
    add_cve_fn: Any,
    add_product_fn: Any,
    add_target_fn: Any,
    add_malware_fn: Any,
) -> str | None:
    found_actor: str | None = None
    for feat in features_list:
        for ident in feat.get("identifiers", []):
            if isinstance(ident, str):
                _scan_cves(ident, add_cve_fn)
        for vp in feat.get("vendors_products", []):
            if isinstance(vp, str):
                add_product_fn(vp)
        for mal in feat.get("malware", []):
            if isinstance(mal, str):
                add_malware_fn(mal)
        if not found_actor:
            for act in feat.get("actors", []):
                if isinstance(act, str) and act.strip():
                    found_actor = act.strip()
                    break
        for vic in feat.get("victims", []):
            if isinstance(vic, str):
                add_target_fn(vic)
        for obs_fact in feat.get("facts", []):
            if isinstance(obs_fact, dict):
                fval = str(obs_fact.get("value", ""))
                _scan_cves(fval, add_cve_fn)
                ftype = str(obs_fact.get("type", "")).lower()
                if any(pt in ftype for pt in _PRODUCT_FACT_TYPES):
                    add_product_fn(fval)
                elif ftype in _MALWARE_FACT_TYPES and len(fval.split()) <= 4:
                    add_malware_fn(fval)
    return found_actor


def _load_catalog_vendors() -> set[str]:
    vendors = {
        "php", "windows", "linux", "apple", "oracle", "microsoft", "cisco",
        "wordpress", "apache", "google", "adobe", "atlassian", "gitlab",
        "vmware", "ivanti", "sonicwall", "fortinet", "palo alto", "palo alto networks",
        "canonical", "drupal", "qualcomm", "node.js", "nodejs", "arista", "axis",
        "beyondtrust", "ahsay", "prestashop", "keycloak", "magento", "redis",
    }
    try:
        from pathlib import Path
        import tomllib
        rules_path = Path("config/profiles/mti/rules.toml")
        if rules_path.is_file():
            with open(rules_path, "rb") as f:
                data = tomllib.load(f)
                catalog_vendors = data.get("rules", {}).get("catalogs", {}).get("technology_vendors", [])
                for v in catalog_vendors:
                    if isinstance(v, str):
                        vendors.add(v.strip().lower())
    except Exception:
        pass
    return vendors


_TECH_VENDORS = _load_catalog_vendors()


def _extract_from_identity(
    identity_keys: list[str],
    add_cve_fn: Any,
    known_malware: set[str] | None = None,
    add_product_fn: Any = None,
) -> str | None:
    found_actor: str | None = None
    malware_set = {m.lower() for m in (known_malware or set())}
    for item in identity_keys:
        if isinstance(item, str):
            _scan_cves(item, add_cve_fn)
            clean = item.strip()
            if ";" in clean:
                if add_product_fn:
                    add_product_fn(clean)
                continue
            clean_low = clean.lower()
            if clean_low in _TECH_VENDORS:
                if add_product_fn:
                    add_product_fn(clean)
                continue
            if not found_actor and not _CVE_REGEX.match(clean) and len(clean.split()) <= 4 and not clean.isdigit():
                if clean_low not in malware_set:
                    found_actor = clean
    return found_actor


def _extract_from_facts(
    facts: list[dict[str, Any]],
    add_cve_fn: Any,
    add_product_fn: Any,
    add_target_fn: Any,
    add_malware_fn: Any,
    evidence_list: list[str],
) -> str | None:
    found_actor: str | None = None
    for f in facts:
        ftype = str(f.get("type", "")).lower()
        val = str(f.get("value", "")).strip()
        ev_items = f.get("evidence", [])
        if isinstance(ev_items, list):
            for e in ev_items:
                e_str = str(e).strip()
                if e_str:
                    evidence_list.append(e_str)
                    _scan_cves(e_str, add_cve_fn)

        _scan_cves(val, add_cve_fn)

        if ftype in ("cve", "vulnerability_id"):
            add_cve_fn(val)
        elif any(at in ftype for at in _THREAT_ACTOR_FACT_TYPES) and not found_actor and val:
            found_actor = val
        elif ftype in _MALWARE_FACT_TYPES and val and len(val.split()) <= 4:
            add_malware_fn(val)
        elif any(tt in ftype for tt in _TARGET_FACT_TYPES) and val:
            add_target_fn(val)
        elif any(pt in ftype for pt in _PRODUCT_FACT_TYPES) and val:
            if not _is_invalid_product_name(val):
                add_product_fn(val)
        elif ftype in ("error_code", "mã lỗi", "lỗi", "issue") and val:
            add_target_fn(val)
    return found_actor


def _extract_incident_entities(
    facts: list[dict[str, Any]],
    identity_keys: list[str] | None = None,
    features_list: list[dict[str, Any]] | None = None,
) -> tuple[str | None, list[str], list[str], list[str], list[str], list[str]]:
    targets: list[str] = []
    cves: list[str] = []
    products: list[str] = []
    evidence_list: list[str] = []
    malware: list[str] = []

    def _add_cve(val: str) -> None:
        clean = val.strip().upper()
        if _CVE_REGEX.match(clean) and clean not in cves:
            cves.append(clean)

    def _add_product(val: str) -> None:
        clean = val.strip()
        if clean and len(clean) <= 100:
            if clean.upper().startswith("CVE-") or _CVE_REGEX.search(clean):
                return
            if _is_invalid_product_name(clean):
                return
            if not any(clean.lower() == p.lower() for p in products):
                products.append(clean)

    def _add_target(val: str) -> None:
        clean = val.strip()
        if clean and len(clean) <= 120:
            if not any(clean.lower() == t.lower() for t in targets):
                targets.append(clean)

    def _add_malware(val: str) -> None:
        clean = val.strip()
        if clean and len(clean) <= 60 and len(clean.split()) <= 4:
            if not any(clean.lower() == m.lower() for m in malware):
                malware.append(clean)

    actor_feat = _extract_from_features(features_list or [], _add_cve, _add_product, _add_target, _add_malware)
    actor_facts = _extract_from_facts(facts, _add_cve, _add_product, _add_target, _add_malware, evidence_list)

    # Check features identity_by_rule for explicit malware identities
    for feat in (features_list or []):
        id_by_rule = feat.get("identity_by_rule", {})
        if isinstance(id_by_rule, dict):
            for rule_dict in id_by_rule.values():
                if isinstance(rule_dict, dict) and "malware" in rule_dict:
                    val = rule_dict["malware"]
                    if isinstance(val, str) and val.strip():
                        _add_malware(val.strip())

    # Check if identity keys contain malware names
    for ik in (identity_keys or []):
        if isinstance(ik, str):
            clean_ik = ik.strip()
            if clean_ik and not _CVE_REGEX.match(clean_ik) and len(clean_ik.split()) <= 5:
                for feat in (features_list or []):
                    if clean_ik in feat.get("malware", []):
                        _add_malware(clean_ik)
                lower_ik = clean_ik.lower()
                if any(term in lower_ik for term in ("ransomware", "stealer", "trojan", "botnet", "loader", "backdoor", "wiper", "rootkit")):
                    _add_malware(clean_ik)

    malware_set = {m.lower() for m in malware}
    actor_id = _extract_from_identity(identity_keys or [], _add_cve, malware_set, _add_product)

    raw_threat_actor = actor_facts or actor_feat or actor_id
    threat_actor = _clean_threat_actor(raw_threat_actor, malware_set, targets)

    return threat_actor, targets, cves, products, evidence_list, malware


_DANGLING_STARTS = (
    "duy trì", "hỗ trợ", "khai thác", "cho phép", "sử dụng", "chiếm quyền",
    "thiệt hại", "gây ra", "tấn công", "ảnh hưởng", "thực hiện", "kết hợp",
    "phát tán", "bao gồm", "the vulnerabilities", "the vulnerability",
    "the exploit", "the attack", "exploited in", "exploited", "enabling", "allowing", "causing"
)

_ANAPHORIC_STARTS = (
    "sự cố có thể", "sự cố này", "sự cố dẫn đến", "sự cố gây",
    "sự việc có thể", "sự việc này", "sự việc dẫn đến",
    "điều này có thể", "điều này dẫn đến", "điều này khiến", "điều này cho phép",
    "vụ việc có thể", "vụ việc này",
    "nguy cơ này", "nguy cơ có thể",
    "tác động có thể", "hậu quả có thể",
    "khai thác thành công có thể", "nếu bị khai thác",
    "nếu khai thác thành công"
)

_VERB_MARKERS = (
    " là ", " có ", " chứa ", " được ", " bị ", " phát hiện ", " cảnh báo ", " tấn công ",
    " khai thác ", " ảnh hưởng ", " sử dụng ", " ghi nhận ", " vận hành ",
    " thực hiện ", " công bố ", " phát hành ", " vá ", " nhắm vào ", " nhắm tới ",
    " gây ", " làm ", " dẫn đến ", " chiếm ", " đánh cắp ", " phát tán ", " lây nhiễm ",
    " lạm dụng ", " mạo danh ", " chiếm quyền ", " cho phép ", " thực thi ", " mở rộng ",
    " kiểm soát ", " tiến tới ", " cấp quyền ", " vượt qua ", " leo thang ", " truy cập ",
    " cài đặt ", " triển khai ", " tống tiền ", " mã hóa ",
    " is ", " are ", " was ", " were ", " has ", " have ", " been ",
    " released ", " addresses ", " reported ", " targets ", " targeted ",
    " exploited ", " enables ", " allows ", " causes ", " operates ",
    " discovered ", " published ", " warns ", " warned ", " patches ",
    " patched ", " exposes ", " exposed ", " steals ", " stolen ",
    " affects ", " affected ", " mitigates ", " provides "
)


def _clean_threat_actor(
    actor: str | None, malware_set: set[str], targets: list[str]
) -> str | None:
    if not actor:
        return None
    act = actor.strip()
    act_lower = act.lower()
    if not act or act_lower in ("none", ":none", "unknown", "n/a", "null", "chưa rõ", "không rõ", "ไม่มี"):
        return None
    if any(ch in act for ch in "{}[];:"):
        return None
    if re.match(r"^(kb\d+|cve-\d+)", act_lower):
        return None
    if act_lower in malware_set:
        return None
    if any(act_lower == t.lower() for t in targets):
        return None
    return act


def _clean_product_name(product: str) -> str:
    clean = product.strip()
    if ";" in clean:
        parts = [p.strip() for p in clean.split(";") if p.strip()]
        if len(parts) == 2:
            vendor, prod = parts
            if vendor.lower() in prod.lower():
                return prod
            return f"{vendor} {prod}"
        elif len(parts) > 2:
            return parts[1] if len(parts[1]) > len(parts[0]) else parts[0]
    return clean


def _dedup_product_names(products: list[str]) -> list[str]:
    cleaned = [_clean_product_name(p) for p in products if p and p.strip()]
    unique: list[str] = []
    for p in sorted(dict.fromkeys(cleaned), key=len, reverse=True):
        p_low = p.lower()
        if not any(p_low in u.lower() or u.lower() in p_low for u in unique):
            unique.append(p)
    return unique


def _is_complete_statement(text: str) -> bool:
    t = text.strip()
    words = t.split()
    if len(words) < 5 or len(t) < 25:
        return False
    t_lower = t.lower()
    if any(t_lower.startswith(ds) for ds in _DANGLING_STARTS):
        return False
    padded = f" {t_lower} "
    has_verb = any(v in padded for v in _VERB_MARKERS)
    if not has_verb:
        return False
    if ";" in t and len(words) < 8:
        return False
    return True


def _evaluate_fact_score(val: str, ftype: str, entities: list[str]) -> int:
    if not _is_complete_statement(val):
        return -100

    val_lower = val.lower().strip()
    if any(phrase in val_lower for phrase in ("listed as", "affected references", "alongside", "affected:", "affects:")):
        return -100

    if ftype in ("affected_product", "affected_vendor", "affected_products", "vendors_products", "vendor", "product"):
        return -100

    score = 0
    matched_ent = [e for e in set(entities) if len(e) >= 3 and e in val_lower]
    score += min(len(matched_ent), 3) * 15

    # Prioritize substantive technical actions and root incident descriptions
    if any(ph in ftype for ph in (
        "attack_technique", "technique", "exploitation", "exploitation_status", "vulnerability",
        "vulnerability_disclosure", "authentication_bypass", "weak_encryption", "security_flaw"
    )):
        score += 45
    elif any(ph in ftype for ph in (
        "summary", "description", "incident_description", "malware_detection",
        "campaign", "attack", "attack_campaign", "advisory", "security_event",
        "security_issue", "malware_campaign", "threat"
    )):
        score += 30
    elif any(ph in ftype for ph in ("impact",)):
        score += 15
    elif any(ph in ftype for ph in ("cve", "identifier")):
        score -= 50

    # Specificity boost: technical vector & attack mechanism keywords
    if any(k in val_lower for k in (
        "lạm dụng", "esc1", "esc8", "chiếm quyền", "rce", "lpe", "bypass", "leo thang", "tiến tới",
        "mạo danh", "đặc quyền", "chứng chỉ", "phishing", "backdoor", "c2", "mở rộng kiểm soát",
        "thực thi mã", "thực thi lệnh", "memory corruption", "tràn bộ nhớ", "tràn bộ đệm",
        "buffer overflow", "heap overflow", "lỗ hổng nghiêm trọng", "zero-day", "xâm nhập",
        "tiêm mã", "chèn mã", "remote code execution", "xác thực", "toàn vẹn", "giả mạo",
        "chèn gói", "lưu lượng", "giao thức", "mã hóa", "cửa sau", "roaming", "điều khiển"
    )):
        score += 30

    # Reward causality, exploit mechanism, and consequence explanations
    if any(k in val_lower for k in (
        "từ đó", "dẫn đến", "nhằm", "khiến", "tiến tới", "để xin", "để khiến",
        "cho phép", "tạo điều kiện", "giúp kẻ tấn công", "tạo cơ hội"
    )):
        score += 15

    # Substantive sentence boost: combines technical action with consequence/impact
    has_action = any(k in val_lower for k in (
        "lạm dụng", "khai thác", "tấn công", "mạo danh", "phishing", "thực thi", "rce", "esc1", "esc8",
        "lỗ hổng", "memory corruption", "tràn bộ nhớ", "tràn bộ đệm", "overflow", "xâm nhập", "bypass",
        "xác thực", "giả mạo", "chèn", "bỏ qua"
    ))
    has_impact = any(k in val_lower for k in (
        "chiếm quyền", "kiểm soát", "mở rộng", "đánh cắp", "từ đó", "dẫn đến", "tiến tới",
        "truy cập trái phép", "leo thang", "thực thi mã", "thực thi lệnh", "memory corruption",
        "lộ lọt", "rò rỉ", "tống tiền", "mã hóa", "toàn vẹn", "tác động", "chiếm đoạt"
    ))
    if has_action and has_impact:
        score += 25

    # Vietnamese natural language bonus
    if re.search(r"[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]", val_lower):
        score += 20

    # Lead Statement Bonus: Mentions entity + core incident/vulnerability event
    lead_event_markers = (
        "có lỗ hổng", "chứa lỗ hổng", "bị khai thác", "lỗ hổng nghiêm trọng",
        "phát hiện lỗ hổng", "bị tấn công", "lạm dụng", "phát tán", "cho phép"
    )
    if matched_ent and any(m in val_lower for m in lead_event_markers):
        score += 35

    # Subject clarity bonus (begins with subject, actor, or entity)
    if any(val_lower.startswith(s) for s in ("kẻ tấn công", "tin tặc", "hacker", "nhóm", "apt", "chiến dịch")):
        score += 15

    if any(val_lower.startswith(e) for e in entities):
        score += 20

    # Heavy penalty for vague, anaphoric secondary openers (lacks standalone context)
    if any(val_lower.startswith(s) for s in _ANAPHORIC_STARTS):
        score -= 50

    if any(val_lower.startswith(ds) for ds in _DANGLING_STARTS):
        score -= 40

    if not matched_ent:
        score -= 20

    if 60 <= len(val) <= 220:
        score += 25
    elif 30 <= len(val) < 60:
        score += 10
    elif len(val) > 280:
        score -= 15

    return score


def _extract_candidate_summary_sentences(facts: list[dict[str, Any]]) -> list[str]:
    candidate_sentences: list[str] = []
    preferred_types = (
        "summary",
        "description",
        "incident_description",
        "malware_detection",
        "campaign",
        "attack",
        "vulnerability_disclosure",
        "advisory",
        "security_event",
        "targeting",
        "threat",
        "malware",
    )

    for f in facts:
        ftype = str(f.get("type", "")).lower()
        val = str(f.get("value", "")).strip()
        if not val or not _is_complete_statement(val):
            continue
        if any(pt in ftype for pt in preferred_types):
            if val not in candidate_sentences:
                candidate_sentences.append(val)

    if not candidate_sentences:
        for f in facts:
            val = str(f.get("value", "")).strip()
            if _is_complete_statement(val) and val not in candidate_sentences:
                candidate_sentences.append(val)

    return candidate_sentences


def _build_service_summary(
    rule_label: str,
    targets: list[str],
    products: list[str],
) -> str:
    clean_products = [_clean_product_name(p) for p in products]
    prod_str = ", ".join(clean_products[:2])
    tgt_str = ", ".join(targets[:2])
    if prod_str and tgt_str:
        return f"Dịch vụ {prod_str} ghi nhận phản ánh {tgt_str}."
    if prod_str:
        return f"Dịch vụ {prod_str} ghi nhận sự cố hoặc phản ánh gián đoạn dịch vụ."
    if tgt_str:
        return f"Ghi nhận phản ánh chất lượng dịch vụ / sự cố liên quan đến {tgt_str}."
    return f"Ghi nhận phản ánh chất lượng dịch vụ MB Bank liên quan đến {rule_label}."


# Alias for backward compatibility with existing tests
_build_sni_summary = _build_service_summary


def _join_naturally(values: list[str]) -> str:
    if len(values) < 2:
        return "".join(values)
    return ", ".join(values[:-1]) + f" và {values[-1]}"


def _format_actor(actor: str | None, capitalize: bool = True) -> str:
    if not actor:
        return ""
    act = actor.strip()
    act_lower = act.lower()
    if act_lower.startswith(("nhóm", "apt", "tin tặc", "hacker")):
        if capitalize:
            return act[0].upper() + act[1:]
        return act[0].lower() + act[1:]
    if capitalize:
        return f"Nhóm {act}"
    return f"nhóm {act}"


def _build_fallback_summary(
    rule_label: str,
    threat_actor: str | None,
    targets: list[str],
    cves: list[str],
    products: list[str],
    is_service: bool = False,
    is_sni: bool = False,
    malware: list[str] | None = None,
) -> str:
    if is_service or is_sni:
        return _build_service_summary(rule_label, targets, products)

    clean_products = _dedup_product_names(products)
    ev_lower = rule_label.lower()
    cve_str = _join_naturally(cves[:2])
    prod_str = _join_naturally(clean_products[:2])
    tgt_str = _join_naturally(targets[:2])
    mal_str = _join_naturally((malware or [])[:2])

    if threat_actor and mal_str:
        target_clause = f" nhằm vào {tgt_str}" if tgt_str else ""
        prod_clause = f" trên {prod_str}" if prod_str else ""
        actor_str = _format_actor(threat_actor, capitalize=True)
        return f"{actor_str} sử dụng mã độc {mal_str}{prod_clause}{target_clause}."

    if mal_str:
        target_clause = f" nhằm vào {tgt_str}" if tgt_str else ""
        prod_clause = f" ảnh hưởng đến {prod_str}" if prod_str else ""
        return f"Phát hiện dòng mã độc mới {mal_str}{prod_clause}{target_clause}."

    if cve_str and prod_str:
        if threat_actor:
            target_clause = f" nhằm vào {tgt_str}" if tgt_str else ""
            actor_str = _format_actor(threat_actor, capitalize=True)
            return f"{actor_str} đã khai thác các lỗ hổng {cve_str} trên {prod_str}{target_clause}."
        return f"Lỗ hổng bảo mật {cve_str} ảnh hưởng đến {prod_str}."
    if cve_str:
        if threat_actor:
            actor_str = _format_actor(threat_actor, capitalize=False)
            return f"Lỗ hổng mới {cve_str} bị {actor_str} khai thác."
        return f"Phát hiện lỗ hổng bảo mật mới {cve_str}."
    if threat_actor and tgt_str:
        target_info = f", {prod_str}" if prod_str else ""
        actor_str = _format_actor(threat_actor, capitalize=True)
        return f"{actor_str} tấn công vào {tgt_str}{target_info}."
    if threat_actor:
        target_info = f" nhắm vào {prod_str}" if prod_str else ""
        actor_str = _format_actor(threat_actor, capitalize=False)
        return f"Phát hiện hoạt động tấn công mạng từ {actor_str}{target_info}."
    if tgt_str and prod_str:
        return f"Ghi nhận sự việc an toàn thông tin nhắm vào {tgt_str}, {prod_str}."
    if tgt_str:
        prod_info = f", {prod_str}" if prod_str else ""
        return f"Ghi nhận sự việc bảo mật nhắm vào {tgt_str}{prod_info}."
    if prod_str:
        if any(k in ev_lower for k in ("outage", "error", "sự cố", "lỗi")):
            return f"Dịch vụ {prod_str} ghi nhận sự cố hoặc phản ánh gián đoạn."
        if any(k in ev_lower for k in ("campaign", "chiến dịch", "tấn công", "attack", "malware", "mã độc")):
            return f"Phát hiện chiến dịch tấn công mạng liên quan đến {prod_str}."
        if any(k in ev_lower for k in ("update", "cập nhật", "delta", "revision")):
            return f"Cập nhật diễn biến kỹ thuật mới liên quan đến {prod_str}."
        return f"Cảnh báo nguy cơ an toàn thông tin và lỗ hổng ảnh hưởng đến {prod_str}."

    return f"Ghi nhận sự việc an toàn thông tin liên quan đến {rule_label}."


def _derive_quick_summary(
    rule_label: str,
    facts: list[dict[str, Any]],
    threat_actor: str | None,
    targets: list[str],
    cves: list[str],
    products: list[str],
    is_service: bool = False,
    is_sni: bool = False,
    malware: list[str] | None = None,
) -> str:
    """Produce 1-2 concise, high-value summary sentences with strict reading comprehension standards."""
    if is_service or is_sni:
        return _build_service_summary(rule_label, targets, products)

    clean_products = [_clean_product_name(p) for p in products]
    entities: list[str] = []
    if threat_actor:
        entities.append(threat_actor.lower())
    for m in (malware or []):
        entities.append(m.lower())
    for cve in cves:
        entities.append(cve.lower())
    for prod in clean_products:
        p_low = prod.lower()
        if len(p_low) >= 4 and p_low not in ("windows", "linux", "cloud", "products"):
            entities.append(p_low)
        if "(" in p_low and ")" in p_low:
            sub = p_low.split("(", 1)[1].split(")", 1)[0].strip()
            if len(sub) >= 2:
                entities.append(sub)
            main_p = p_low.split("(", 1)[0].strip()
            if len(main_p) >= 4:
                entities.append(main_p)
        # Also extract meaningful sub-words (e.g. "teamviewer" from "teamviewer client")
        for word in p_low.split():
            clean_w = word.strip(";,().")
            if len(clean_w) >= 4 and clean_w not in (
                "client", "server", "software", "windows", "linux", "cloud",
                "system", "services", "service", "products", "enterprise", "edition"
            ):
                if clean_w not in entities:
                    entities.append(clean_w)
    for tgt in targets:
        if len(tgt.strip()) >= 4:
            entities.append(tgt.strip().lower())

    scored_facts: list[tuple[int, str]] = []
    seen_cands: set[str] = set()

    for f in facts:
        ftype = str(f.get("type", "")).lower()
        candidates: list[str] = []
        val = str(f.get("value", "")).strip()
        if val:
            candidates.append(val)
        ev_list = f.get("evidence", [])
        if isinstance(ev_list, list):
            for ev in ev_list:
                ev_str = str(ev).strip()
                if ev_str and ev_str not in candidates:
                    candidates.append(ev_str)
        elif isinstance(ev_list, str) and ev_list.strip():
            candidates.append(ev_list.strip())

        for cand in candidates:
            if cand in seen_cands:
                continue
            seen_cands.add(cand)
            score = _evaluate_fact_score(cand, ftype, entities)
            if score > -60:
                scored_facts.append((score, cand))

    scored_facts.sort(key=lambda item: item[0], reverse=True)
    if scored_facts and scored_facts[0][0] >= 15:
        best_sentence = scored_facts[0][1].rstrip(".")
        if len(best_sentence) > 220:
            best_sentence = best_sentence[:217].rsplit(" ", 1)[0] + "..."
        return f"{best_sentence}."

    return _build_fallback_summary(
        rule_label,
        threat_actor,
        targets,
        cves,
        products,
        is_service=is_service,
        is_sni=is_sni,
        malware=malware,
    )


def _query_source_info(cursor: sqlite3.Cursor, inc_id: str) -> tuple[int | None, str | None]:
    msg_id = None
    canon_url = None
    try:
        cursor.execute(
            """
            SELECT message_id, canonical_url
            FROM incident_sources
            WHERE incident_id = ?
            ORDER BY message_id DESC
            LIMIT 1
            """,
            (inc_id,),
        )
        src_row = cursor.fetchone()
        if src_row:
            msg_id = int(src_row[0]) if src_row[0] is not None else None
            canon_url = str(src_row[1]) if src_row[1] else None
    except sqlite3.Error:
        pass

    if msg_id is None:
        try:
            cursor.execute(
                "SELECT message_id FROM observations WHERE incident_id = ? ORDER BY message_id DESC LIMIT 1",
                (inc_id,),
            )
            obs_row = cursor.fetchone()
            if obs_row and obs_row[0] is not None:
                msg_id = int(obs_row[0])
        except sqlite3.Error:
            pass

    return msg_id, canon_url


def _parse_identity_payload(identity_raw: str) -> list[str]:
    if not identity_raw:
        return []
    try:
        parsed = json.loads(identity_raw)
        return [str(item) for item in parsed] if isinstance(parsed, list) else []
    except Exception:
        return []


def _query_observation_features(cursor: sqlite3.Cursor, inc_id: str) -> list[dict[str, Any]]:
    try:
        cursor.execute(
            """
            SELECT features_json
            FROM observations
            WHERE incident_id = ?
            ORDER BY message_id DESC
            """,
            (inc_id,),
        )
        features = []
        for r in cursor.fetchall():
            if r[0]:
                try:
                    data = json.loads(r[0])
                    if isinstance(data, dict):
                        features.append(data)
                except Exception:
                    pass
        return features
    except Exception:
        return []


def _query_canonical_summary(cursor: sqlite3.Cursor, inc_id: str) -> str | None:
    try:
        cursor.execute(
            """
            SELECT audit_json FROM observations
            WHERE incident_id = ?
            ORDER BY message_id DESC
            """,
            (inc_id,),
        )
        for row in cursor.fetchall():
            audit = json.loads(row[0]) if row[0] else {}
            summary = audit.get("canonical_summary") if isinstance(audit, dict) else None
            if isinstance(summary, str) and summary.strip():
                return summary.strip()
    except (sqlite3.Error, json.JSONDecodeError, TypeError):
        pass
    return None


def _connect_sqlite_ro(path: Path) -> sqlite3.Connection | None:
    """Safely open SQLite database in read-only mode, with robust fallback."""
    try:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    except Exception:
        pass
    try:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    except Exception:
        pass
    try:
        return sqlite3.connect(str(path.resolve()))
    except Exception:
        return None


SEVERITY_ORDER: dict[str, int] = {
    "CRITICAL": 0,
    "HIGH": 1,
    "MEDIUM": 2,
    "LOW": 3,
    "INFO": 4,
}


def severity_rank(sev: str) -> int:
    """Return numeric rank for severity sorting (lower is more critical)."""
    return SEVERITY_ORDER.get(sev.strip().upper(), 99)


def _stored_severity(features_list: list[dict[str, Any]]) -> str | None:
    priorities = [
        str(features.get("priority", "")).upper()
        for features in features_list
        if str(features.get("priority", "")).upper() in SEVERITY_ORDER
    ]
    return min(priorities, key=severity_rank) if priorities else None


def _query_matched_rules(cursor: sqlite3.Cursor, incident_id: str) -> tuple[dict[str, str], ...]:
    try:
        rows = cursor.execute(
            """SELECT DISTINCT d.rule_id, d.policy_hash, s.payload_json
               FROM observation_rule_decisions AS d
               LEFT JOIN rule_policy_snapshots AS s ON s.policy_hash = d.policy_hash
               WHERE d.incident_id = ? ORDER BY d.rule_id ASC""", (incident_id,)
        ).fetchall()
    except sqlite3.Error:
        return ()
    result: list[dict[str, str]] = []
    for rule_id, _policy_hash, payload_json in rows:
        description = priority = ""
        try:
            payload = json.loads(payload_json or "{}")
            for rule in payload.get("rules", ()):
                if rule.get("id") == rule_id:
                    description = str(rule.get("description", ""))
                    priority = str(rule.get("priority", ""))
                    break
        except (TypeError, json.JSONDecodeError):
            pass
        result.append({"id": str(rule_id), "description": description, "priority": priority})
    return tuple(result)


def _current_rule_metadata(profile_id: str) -> dict[str, dict[str, str]]:
    try:
        document = tomllib.loads(
            (_DEFAULT_CONFIG_PATH.parent / "profiles" / profile_id / "rules.toml").read_text(
                encoding="utf-8"
            )
        )
        entries = document.get("rules", {}).get("entries", ())
        return {
            str(rule["id"]): {
                "description": str(rule.get("description", "")),
                "priority": str(rule.get("priority", "")),
            }
            for rule in entries
            if isinstance(rule, dict) and rule.get("id")
        }
    except (OSError, tomllib.TOMLDecodeError, AttributeError):
        return {}


def load_incident_cards(
    database_path: Path | None = None,
    source_channel: str | None = None,
    limit: int | None = 50,
    incident_ids: tuple[str, ...] | None = None,
    profile_id: str = "mti",
) -> list[IncidentCard]:
    """Safely query incidents and build cards with clickable source links.

    Guaranteed fail-safe: never raises an uncaught exception, returns empty list on error.
    """
    if database_path is None:
        database_path = resolve_profile_database(profile_id)
        if database_path is None:
            state_dir = resolve_state_dir("", os.environ)
            if profile_id != "mti":
                candidate_dbs = [
                    state_dir / profile_id / "state.sqlite",
                    state_dir / profile_id / f"{profile_id}-state.sqlite",
                    state_dir / f"{profile_id}-state.sqlite",
                ]
                database_path = next(
                    (p for p in candidate_dbs if p.exists()),
                    state_dir / profile_id / "state.sqlite",
                )
            else:
                database_path = state_dir / "mti-state.sqlite"

    if not database_path.exists():
        return []

    if source_channel is None:
        try:
            from ui._lib.profiles_manager import get_profile, resolve_channel_value

            profile_obj = get_profile(profile_id)
            prov_file = _resolve_provider_file(_DEFAULT_CONFIG_PATH.parent, profile_obj)
            if prov_file.exists():
                import tomllib

                prov_data = tomllib.loads(prov_file.read_text(encoding="utf-8"))
                raw_channel = prov_data.get("providers", {}).get("telegram", {}).get("source_channel", "")
                resolved = resolve_channel_value(raw_channel, profile_id)
                if resolved:
                    source_channel = resolved
        except Exception:
            pass

    conn = _connect_sqlite_ro(database_path)
    if not conn:
        return []

    try:
        cursor = conn.cursor()

        query = """
            SELECT incident_id, first_seen_at, last_seen_at,
                   identity_json, current_facts_json,
                   (SELECT COUNT(1) FROM incident_sources WHERE incident_sources.incident_id = incidents.incident_id),
                   (SELECT COUNT(1) FROM incident_revisions WHERE incident_revisions.incident_id = incidents.incident_id)
            FROM incidents
        """
        params: list[Any] = []
        if incident_ids is not None:
            if not incident_ids:
                return []
            query += " WHERE incident_id IN (" + ",".join("?" for _ in incident_ids) + ")"
            params.extend(incident_ids)
        query += " ORDER BY last_seen_at DESC, incident_id ASC"
        if limit is not None:
            query += " LIMIT ?"
            cursor.execute(query, (*params, limit))
        else:
            cursor.execute(query, params)
        rows = cursor.fetchall()

        from ui._lib.profiles_manager import get_profile

        profile = get_profile(profile_id)
        is_service = getattr(profile, "is_service_domain", False) or (profile_id == "sni")
        current_rules = _current_rule_metadata(profile_id)
        cards: list[IncidentCard] = []
        for row in rows:
            inc_id = str(row[0])
            first_seen = str(row[1])
            last_seen = str(row[2])
            identity_keys = _parse_identity_payload(str(row[3]))
            facts = _parse_facts_payload(str(row[4]))
            obs_count = int(row[5]) if row[5] is not None else 0
            rev_count = int(row[6]) if row[6] is not None else 0

            obs_features = _query_observation_features(cursor, inc_id)
            matched_rules = _query_matched_rules(cursor, inc_id)
            matched_rules = tuple(
                {
                    "id": rule["id"],
                    "description": rule["description"] or current_rules.get(rule["id"], {}).get("description", ""),
                    "priority": rule["priority"] or current_rules.get(rule["id"], {}).get("priority", ""),
                }
                for rule in matched_rules
            )
            if matched_rules:
                priorities = [
                    rule["priority"].strip().upper()
                    for rule in matched_rules
                    if rule.get("priority") and rule["priority"].strip().upper() in SEVERITY_ORDER
                ]
                severity = min(priorities, key=severity_rank) if priorities else (_stored_severity(obs_features) or "UNKNOWN")
                legacy_rule_trace_missing = False
            else:
                severity = "UNKNOWN"
                legacy_rule_trace_missing = True

            profile_data_map: dict[str, Any] | None = None
            if is_service or profile_id == "sni":
                for feat in obs_features:
                    pdata = feat.get("profile_data")
                    if isinstance(pdata, dict) and pdata:
                        profile_data_map = pdata
                        break

                if profile_data_map is not None:
                    threat_actor = None
                    cves = ()
                    malware = ()
                    services = [
                        str(f["profile_data"]["service"]).strip()
                        for f in obs_features
                        if isinstance(f.get("profile_data"), dict) and f["profile_data"].get("service")
                    ]
                    products = tuple(dict.fromkeys(s for s in services if s))
                    symptoms = [
                        str(f["profile_data"]["symptom"]).strip()
                        for f in obs_features
                        if isinstance(f.get("profile_data"), dict) and f["profile_data"].get("symptom")
                    ]
                    targets = tuple(dict.fromkeys(s for s in symptoms if s))
                    evidence_list = [
                        str(fact.get("value", "")).strip()
                        for feat in obs_features
                        for fact in feat.get("facts", [])
                        if str(fact.get("value", "")).strip()
                    ]
                else:
                    threat_actor, targets_list, cves_list, products_list, evidence_list, malware_list = _extract_incident_entities(
                        facts, identity_keys=identity_keys, features_list=obs_features
                    )
                    targets = tuple(targets_list)
                    cves = tuple(cves_list)
                    products = tuple(products_list)
                    malware = tuple(malware_list)
            else:
                threat_actor, targets_list, cves_list, products_list, evidence_list, malware_list = _extract_incident_entities(
                    facts, identity_keys=identity_keys, features_list=obs_features
                )
                targets = tuple(targets_list)
                cves = tuple(cves_list)
                products = tuple(products_list)
                malware = tuple(malware_list)

            msg_id, canon_url = _query_source_info(cursor, inc_id)
            direct_url = format_source_url(source_channel, msg_id, canon_url)
            summary = _query_canonical_summary(cursor, inc_id) or _derive_quick_summary(
                ", ".join(rule["id"] for rule in matched_rules) or "incident",
                facts,
                threat_actor,
                list(targets),
                list(cves),
                list(products),
                is_service=is_service,
                is_sni=(profile_id == "sni"),
                malware=list(malware),
            )

            cards.append(
                IncidentCard(
                    incident_id=inc_id,
                    matched_rules=matched_rules,
                    severity=severity,
                    first_seen_at=first_seen,
                    last_seen_at=last_seen,
                    observation_count=obs_count,
                    revision_count=rev_count,
                    threat_actor=threat_actor,
                    targets=targets,
                    cves=cves,
                    affected_products=products,
                    evidence_summary=tuple(evidence_list[:5]),
                    source_message_id=msg_id,
                    source_url=direct_url,
                    summary=summary,
                    legacy_rule_trace_missing=legacy_rule_trace_missing,
                    profile_data=profile_data_map,
                    malware=malware,
                )
            )

        # Sort by severity descending: CRITICAL -> HIGH -> MEDIUM -> LOW
        # Stable sort preserves the last_seen_at DESC order within each severity level
        cards.sort(key=lambda c: c.last_seen_at, reverse=True)
        cards.sort(key=lambda c: severity_rank(c.severity))

        conn.close()
        return cards
    except Exception:
        return []


def _inspect_db_metrics(db_file: Path) -> tuple[str, str, int, int]:
    """Retrieve checkpoint, checkpoint_time, total_incidents, total_observations from SQLite."""
    chk, chk_time, total_inc, total_obs = "None", "None", 0, 0
    if not db_file.exists():
        return chk, chk_time, total_inc, total_obs

    conn = _connect_sqlite_ro(db_file)
    if not conn:
        return chk, chk_time, total_inc, total_obs

    try:
        c = conn.cursor()
        try:
            row = c.execute(
                "SELECT message_id, updated_at FROM checkpoint WHERE singleton = 1"
            ).fetchone()
            if row and row[0] is not None:
                from ui._lib.profiles_manager import format_checkpoint_timestamp

                chk = str(row[0])
                if row[1]:
                    chk_time = format_checkpoint_timestamp(str(row[1]))
        except Exception:
            pass
        try:
            row = c.execute("SELECT COUNT(1) FROM incidents").fetchone()
            if row:
                total_inc = int(row[0])
        except Exception:
            pass
        try:
            row = c.execute("SELECT COUNT(1) FROM observations").fetchone()
            if row:
                total_obs = int(row[0])
        except Exception:
            pass
    finally:
        conn.close()

    return chk, chk_time, total_inc, total_obs


def _inspect_state_json_checkpoint(state_json: Path) -> tuple[str, str]:
    """Read checkpoint and timestamp from state.json."""
    if not state_json.exists():
        return "None", "None"
    try:
        from ui._lib.profiles_manager import format_checkpoint_timestamp

        data = json.loads(state_json.read_text(encoding="utf-8"))
        mid = data.get("last_processed_message_id")
        ts = data.get("updated_at")
        chk = str(mid) if mid is not None else "None"
        chk_time = format_checkpoint_timestamp(str(ts)) if ts else "None"
        return chk, chk_time
    except Exception:
        return "None", "None"


def _resolve_provider_file(config_root: Path, profile: Any) -> Path:
    """Dynamically resolve the provider TOML file from profile configuration."""
    if profile:
        pid = getattr(profile, "id", "")
        if pid:
            std_p = config_root / "profiles" / pid / "providers.toml"
            if std_p.exists():
                return std_p
        if getattr(profile, "config_file", ""):
            cfg_p = config_root / profile.config_file
            if cfg_p.exists():
                try:
                    import tomllib

                    cfg_doc = tomllib.loads(cfg_p.read_text(encoding="utf-8"))
                    for inc in cfg_doc.get("includes", []):
                        if "provider" in str(inc):
                            cand1 = Path(cfg_p.parent / str(inc)).resolve()
                            if cand1.exists():
                                return cand1
                            cand2 = Path(config_root / str(inc)).resolve()
                            if cand2.exists():
                                return cand2
                except Exception:
                    pass
    cand_mti = config_root / "profiles" / "mti" / "providers.toml"
    if cand_mti.exists():
        return cand_mti
    return config_root / "providers.toml"


def get_source_and_vendor_status(
    config_root: Path | None = None,
    profile_id: str = "mti",
) -> dict[str, Any]:
    """Extract current info source and vendor telemetry for dashboard cards."""
    if config_root is None:
        config_root = _DEFAULT_CONFIG_PATH.parent

    result: dict[str, Any] = {
        "source_type": "telegram",
        "source_channel": "Not configured",
        "source_checkpoint": "None",
        "source_checkpoint_time": "None",
        "analyzer_vendor": "codex",
        "analyzer_model": "gpt-6-luna",
        "analyzer_binary": "",
        "total_incidents": 0,
        "total_observations": 0,
    }

    try:
        import tomllib

        comp_file = config_root / "components.toml"
        if comp_file.exists():
            comp_data = tomllib.loads(comp_file.read_text(encoding="utf-8"))
            components = comp_data.get("components", {})
            result["source_type"] = components.get("source", "telegram")
            result["analyzer_vendor"] = components.get("analyzer", "codex")

        from ui._lib.profiles_manager import get_profile, resolve_channel_value

        profile = get_profile(profile_id)
        prov_file = _resolve_provider_file(config_root, profile)
        if prov_file.exists():
            prov_data = tomllib.loads(prov_file.read_text(encoding="utf-8"))
            providers = prov_data.get("providers", {})
            tg = providers.get("telegram", {})
            raw_channel = tg.get("source_channel", "")
            result["source_channel"] = resolve_channel_value(raw_channel, profile_id)

            from mbi.composition.builtins import resolve_analyzer_metadata

            meta = resolve_analyzer_metadata(result.get("analyzer_vendor", ""), providers)
            result["analyzer_model"] = meta["model"]
            result["analyzer_binary"] = meta["binary"]

        target_db = resolve_profile_database(profile_id)
        if target_db is None or not target_db.exists():
            state_dir = resolve_state_dir("", os.environ)
            candidate_dbs = [
                state_dir / profile_id / "state.sqlite",
                state_dir / profile_id / f"{profile_id}-state.sqlite",
                state_dir / f"{profile_id}-state.sqlite",
            ]
            if profile_id == "mti":
                candidate_dbs.extend([
                    state_dir / "mti" / "state.sqlite",
                    state_dir / "mti-state.sqlite",
                ])
            target_db = next(
                (p for p in candidate_dbs if p.exists()),
                state_dir / profile_id / "state.sqlite",
            )

        chk, chk_time, total_inc, total_obs = _inspect_db_metrics(target_db)
        result["source_checkpoint"] = chk
        result["source_checkpoint_time"] = chk_time
        result["total_incidents"] = total_inc
        result["total_observations"] = total_obs

        # Fallback to state.json if SQLite checkpoint is None
        if result["source_checkpoint"] == "None":
            candidate_jsons = []
            if profile_id != "mti":
                candidate_jsons.extend(
                    [
                        state_dir / profile_id / "state.json",
                        state_dir / f"state_{profile_id}.json",
                    ]
                )
            else:
                candidate_jsons.append(state_dir / "state.json")
            for json_path in candidate_jsons:
                f_chk, f_chk_time = _inspect_state_json_checkpoint(json_path)
                if f_chk != "None":
                    result["source_checkpoint"] = f_chk
                    result["source_checkpoint_time"] = f_chk_time
                    break
    except Exception:
        pass

    return result
