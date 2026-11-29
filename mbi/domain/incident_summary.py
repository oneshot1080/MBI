"""Single source of truth for incident entity extraction and reading comprehension summary generation."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# Regular expressions and fact classification sets
_CVE_REGEX = re.compile(
    r"\b(?:CVE-\d{4}-\d{4,7}|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4})\b",
    re.IGNORECASE,
)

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

_NON_VICTIM_TARGET_TYPES = frozenset({
    "targeted_credentials",
    "targeted_data",
    "targeted_assets",
    "target_data",
})

_NON_SUMMARY_ALL_FACT_TYPES = frozenset({
    "affected_product",
    "affected_vendor",
    "affected_products",
    "vendors_products",
    "vendor",
    "product",
    "recommendation",
    "recommendations",
    "remediation",
    "mitigation",
    "mitigations",
    "poc_status",
    "cvss_score",
    "cvss",
    "reference",
    "references",
    "source_url",
    "detection",
    "detection_rule",
    "detection_signature",
    "signature",
})

_NON_SUMMARY_VALUE_ONLY_TYPES = frozenset({
    "cve",
    "identifier",
    "identifiers",
    "delivery_vector",
    "targeted_credentials",
    "targeted_data",
    "data_stolen",
    "affected_entity",
    "affected_entities",
    "brand_impersonation",
    "campaign_name",
    "compromised_package",
    "attack_mechanism",
    "infrastructure_abuse",
    "target",
    "victim",
    "victims",
})

_RECOMMENDATION_STARTS = (
    "khuyến nghị",
    "vá ngay",
    "nên nâng cấp",
    "cần kiểm tra",
    "cần ưu tiên",
    "ưu tiên vá",
    "ưu tiên kiểm tra",
    "cần theo dõi",
    "hãy cập nhật",
    "người dùng nên",
    "quản trị viên nên",
    "tổ chức nên",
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

_DANGLING_STARTS = (
    "duy trì", "hỗ trợ", "khai thác", "cho phép", "sử dụng", "chiếm quyền",
    "thiệt hại", "gây ra", "tấn công", "ảnh hưởng", "thực hiện", "kết hợp",
    "phát tán", "bao gồm", "đánh cắp", "giả mạo", "cấy ", "triển khai",
    "cài đặt", "vượt qua", "leo thang", "truy cập", "làm lộ", "rò rỉ",
    "bắt đầu", "nhằm ", "tạo ", "chèn ", "lợi dụng", "xâm nhập",
    "trong đó", "có thể bị", "có thể dẫn", "có thể gây", "có thể cho phép",
    "dẫn tới", "dẫn đến", "giúp kẻ tấn công", "để truy cập", "để thực thi",
    "khuyến nghị", "vá ngay", "nên nâng cấp", "cần kiểm tra", "cần ưu tiên", "hãy cập nhật",
    "the vulnerabilities", "the vulnerability",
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
    " thực hiện ", " công bố ", " phát hành ", " vá ", " nhắm vào ", " nhắm tới ", " nhắm ",
    " gây ", " làm ", " dẫn đến ", " chiếm ", " đánh cắp ", " phát tán ", " lây nhiễm ",
    " lạm dụng ", " mạo danh ", " giả mạo ", " lừa ", " chạy ", " lợi dụng ", " xâm nhập ",
    " cấy ", " rò rỉ ", " tiết lộ ", " công khai ", " xác nhận ", " điều tra ", " thu thập ",
    " đe dọa ", " chiếm quyền ", " cho phép ", " thực thi ", " mở rộng ",
    " kiểm soát ", " tiến tới ", " cấp quyền ", " vượt qua ", " leo thang ", " truy cập ",
    " cài đặt ", " triển khai ", " tống tiền ", " mã hóa ",
    " is ", " are ", " was ", " were ", " has ", " have ", " been ",
    " released ", " addresses ", " reported ", " targets ", " targeted ",
    " exploited ", " enables ", " allows ", " causes ", " operates ",
    " discovered ", " published ", " warns ", " warned ", " patches ",
    " patched ", " exposes ", " exposed ", " steals ", " stolen ",
    " affects ", " affected ", " mitigates ", " provides "
)


_DEFAULT_TECH_VENDORS: frozenset[str] = frozenset({
    "php", "windows", "linux", "apple", "oracle", "microsoft", "cisco",
    "wordpress", "apache", "google", "adobe", "atlassian", "gitlab",
    "vmware", "ivanti", "sonicwall", "fortinet", "palo alto", "palo alto networks",
    "canonical", "drupal", "qualcomm", "node.js", "nodejs", "arista", "axis",
    "beyondtrust", "ahsay", "prestashop", "keycloak", "magento", "redis",
    "amazon web services", "aws", "ibm", "red hat", "broadcom", "sap",
    "salesforce", "servicenow", "cloudflare", "check point", "citrix", "f5",
    "github", "hashicorp", "elastic", "mongodb", "confluent", "okta",
    "ping identity", "cyberark", "thales", "utimaco", "nvidia", "intel",
    "amd", "docker", "linux foundation",
    "watchguard", "shopware", "meshcentral", "meshcentral agent", "meshagent",
    "synology", "ubiquiti", "gstreamer", "openmage", "ruby", "splunk",
    "nginx", "postgresql", "mysql", "clickhouse", "spring",
})


def load_catalog_vendors(extra_vendors: Iterable[str] | None = None) -> set[str]:
    vendors = set(_DEFAULT_TECH_VENDORS)
    if extra_vendors:
        for v in extra_vendors:
            if isinstance(v, str) and v.strip():
                vendors.add(v.strip().lower())
    return vendors


_TECH_VENDORS = load_catalog_vendors()


def scan_cves(text: str, add_cve_fn: Any) -> None:
    for match in _CVE_REGEX.findall(text):
        add_cve_fn(match)


def is_invalid_product_name(val: str) -> bool:
    v_low = val.lower().strip()
    if not v_low:
        return True
    if any(phrase in v_low for phrase in (
        "listed as", "alongside", "affected references", "reference alongside",
        "referred to", "reported as", "vulnerability in", "allows remote",
        "flaws in", "critical infrastructure", "affected:", "affects:",
        "preliminary", "investigation", "published by", "reported by",
        "cũng bị ảnh hưởng", "bị ảnh hưởng", "đang bị khai thác",
        "không rõ", "chưa rõ", "được nêu trong", "bản cập nhật bảo mật",
        "lỗ hổng trong", "lỗ hổng trên", "có thể dẫn đến", "cho phép kẻ tấn công",
    )):
        return True
    padded = f" {v_low} "
    if any(v in padded for v in _VERB_MARKERS):
        return True
    words = val.split()
    if len(words) > 3 and v_low.endswith((".", "!", "?")):
        return True
    if len(words) > 5 and any(
        w in padded
        for w in (
            " and ", " with ", " for ", " from ", " that ", " this ", " or ", " in ",
            " và ", " hoặc ", " cũng ", " của ", " trong ", " với ", " trên ", " tại ", " từ ", " đến ", " cho ",
        )
    ):
        return True
    return False


def dedupe_product_names(products: Iterable[str]) -> list[str]:
    """Clean and deduplicate product names, dropping bare vendor prefixes and redundant suffixes."""
    cleaned: list[str] = []
    seen: set[str] = set()
    expanded_raw: list[str] = []
    for raw in products:
        if not raw:
            continue
        if "|" in raw:
            expanded_raw.extend(part.strip() for part in raw.split("|") if part.strip())
        else:
            expanded_raw.append(raw)
    for raw in expanded_raw:
        if not raw or is_invalid_product_name(raw):
            continue
        item = clean_product_name(raw)
        if not item or is_invalid_product_name(item):
            continue
        low = item.lower()
        if low not in seen:
            seen.add(low)
            cleaned.append(item)

    lows = [p.lower() for p in cleaned]
    result: list[str] = []
    for idx, prod in enumerate(cleaned):
        p_low = lows[idx]
        words = prod.split()
        # Drop single-word vendor name when a more specific "<Vendor> <Product>" exists
        if len(words) == 1 and any(
            j != idx and other.startswith(f"{p_low} ") for j, other in enumerate(lows)
        ):
            continue
        # Drop bare product name when "<Vendor> <Product>" already ends with it
        if any(j != idx and other.endswith(f" {p_low}") for j, other in enumerate(lows)):
            continue
        result.append(prod)
    return result


def clean_threat_actor(
    actor: str | None,
    malware_set: set[str],
    targets: list[str],
    products: list[str] | None = None,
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
    if act_lower in malware_set or act_lower in _TECH_VENDORS:
        return None
    if any(act_lower == t.lower() for t in targets):
        return None
    if products:
        for p in products:
            p_low = clean_product_name(p).lower().strip()
            if not p_low:
                continue
            if act_lower == p_low or p_low.startswith(f"{act_lower} ") or act_lower.startswith(f"{p_low} "):
                return None
    return act


def clean_product_name(product: str) -> str:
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


def dedup_product_names(products: list[str]) -> list[str]:
    cleaned = [clean_product_name(p) for p in products if p and p.strip()]
    unique: list[str] = []
    for p in sorted(dict.fromkeys(cleaned), key=len, reverse=True):
        p_low = p.lower()
        if not any(p_low in u.lower() or u.lower() in p_low for u in unique):
            unique.append(p)
    return unique


def extract_from_features(  # noqa: C901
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
                scan_cves(ident, add_cve_fn)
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
                scan_cves(fval, add_cve_fn)
                ftype = str(obs_fact.get("type", "")).lower()
                if any(pt in ftype for pt in _PRODUCT_FACT_TYPES):
                    add_product_fn(fval)
                elif ftype in _MALWARE_FACT_TYPES and len(fval.split()) <= 4:
                    add_malware_fn(fval)
    return found_actor


def extract_from_facts(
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
        if isinstance(ev_items, (list, tuple)):
            for e in ev_items:
                e_str = str(e).strip()
                if e_str:
                    evidence_list.append(e_str)
                    scan_cves(e_str, add_cve_fn)

        scan_cves(val, add_cve_fn)

        if ftype in ("cve", "vulnerability_id"):
            add_cve_fn(val)
        elif any(at in ftype for at in _THREAT_ACTOR_FACT_TYPES) and not found_actor and val:
            found_actor = val
        elif ftype in _MALWARE_FACT_TYPES and val and len(val.split()) <= 4:
            add_malware_fn(val)
        elif ftype not in _NON_VICTIM_TARGET_TYPES and any(tt in ftype for tt in _TARGET_FACT_TYPES) and val:
            add_target_fn(val)
        elif any(pt in ftype for pt in _PRODUCT_FACT_TYPES) and val:
            if not is_invalid_product_name(val):
                add_product_fn(val)
        elif ftype in ("error_code", "mã lỗi", "lỗi", "issue") and val:
            add_target_fn(val)
    return found_actor


def extract_from_identity(
    identity_keys: list[str],
    add_cve_fn: Any,
    known_malware: set[str] | None = None,
    add_product_fn: Any = None,
    known_products: set[str] | None = None,
) -> str | None:
    found_actor: str | None = None
    malware_set = {m.lower() for m in (known_malware or set())}
    product_set = {clean_product_name(p).lower().strip() for p in (known_products or set()) if p and p.strip()}
    for item in identity_keys:
        if isinstance(item, str):
            scan_cves(item, add_cve_fn)
            clean = item.strip()
            if ";" in clean:
                if add_product_fn:
                    add_product_fn(clean)
                continue
            clean_low = clean.lower()
            is_known_prod = clean_low in _TECH_VENDORS or any(
                clean_low == p or p.startswith(f"{clean_low} ") or clean_low.startswith(f"{p} ")
                for p in product_set
            )
            if is_known_prod:
                if add_product_fn:
                    add_product_fn(clean)
                continue
            if not found_actor and not _CVE_REGEX.match(clean) and len(clean.split()) <= 4 and not clean.isdigit():
                if clean_low not in malware_set:
                    found_actor = clean
    return found_actor


def extract_incident_entities(  # noqa: C901
    facts: list[dict[str, Any]],
    identity_keys: list[str] | None = None,
    features_list: list[dict[str, Any]] | None = None,
) -> tuple[str | None, list[str], list[str], list[str], list[str], list[str]]:
    """Extract and categorize threat actor, targets, CVEs, affected products, evidence, and malware."""
    targets: list[str] = []
    cves: list[str] = []
    products: list[str] = []
    evidence_list: list[str] = []
    malware: list[str] = []

    def _add_cve(val: str) -> None:
        clean = val.strip().upper()
        if _CVE_REGEX.fullmatch(clean) and clean not in cves:
            cves.append(clean)

    def _add_product(val: str) -> None:
        clean = val.strip()
        if clean and len(clean) <= 100:
            if clean.upper().startswith("CVE-") or _CVE_REGEX.search(clean):
                return
            if is_invalid_product_name(clean):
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

    actor_feat = extract_from_features(features_list or [], _add_cve, _add_product, _add_target, _add_malware)
    actor_facts = extract_from_facts(facts, _add_cve, _add_product, _add_target, _add_malware, evidence_list)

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
                if re.search(
                    r"\b(?:ransomware|stealer|infostealer|trojan|botnet|loader|backdoor|wiper|rootkit|rat|implant|dropper|spyware)\b",
                    lower_ik,
                ):
                    _add_malware(clean_ik)

    malware_set = {m.lower() for m in malware}
    product_set = {clean_product_name(p).lower().strip() for p in products if p and p.strip()}
    actor_id = extract_from_identity(
        identity_keys or [], _add_cve, malware_set, _add_product, known_products=product_set
    )

    raw_threat_actor = actor_facts or actor_feat or actor_id
    products = dedupe_product_names(products)
    threat_actor = clean_threat_actor(raw_threat_actor, malware_set, targets, products=products)

    return threat_actor, targets, cves, products, evidence_list, malware


def is_complete_statement(text: str) -> bool:
    t = text.strip()
    words = t.split()
    if len(words) < 5 or len(t) < 25:
        return False
    # Reject lowercase sentence fragments (e.g., "trong đó có...", "có thể bị...")
    # while still permitting lowercase brand names like "n8n", "ipTIME", "iOS", "macOS".
    if t[0].islower() and not re.match(r"^[a-z0-9][a-zA-Z0-9._-]*[A-Z0-9]", t):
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
    comma_parts = [p.strip() for p in t.split(",") if p.strip()]
    if (
        len(comma_parts) >= 3
        and not any(v in f" {comma_parts[0].lower()} " for v in _VERB_MARKERS)
        and sum(len(p.split()) <= 5 for p in comma_parts) >= len(comma_parts) - 1
    ):
        return False
    return True


def evaluate_fact_score(val: str, ftype: str, entities: list[str]) -> int:  # noqa: C901
    """Evaluate reading comprehension score for an incident summary candidate sentence."""
    if not is_complete_statement(val):
        return -100

    val_lower = val.lower().strip()
    if any(phrase in val_lower for phrase in ("listed as", "affected references", "alongside", "affected:", "affects:")):
        return -100
    if any(val_lower.startswith(rec) for rec in _RECOMMENDATION_STARTS):
        return -100

    if ftype in _NON_SUMMARY_ALL_FACT_TYPES:
        return -100

    score = 0
    matched_ent = [e for e in set(entities) if len(e) >= 3 and e in val_lower]
    score += min(len(matched_ent), 3) * 15

    # Prioritize substantive technical actions and root incident descriptions
    if any(ph in ftype for ph in (
        "attack_technique", "technique", "exploitation", "exploitation_status", "vulnerability",
        "vulnerability_disclosure", "authentication_bypass", "weak_encryption", "security_flaw",
        "supply_chain_compromise", "compromised_package", "attack_mechanism", "data_breach", "root_cause"
    )):
        score += 45
    elif any(ph in ftype for ph in (
        "summary", "description", "incident_description", "incident_overview", "campaign_overview",
        "malware_detection", "campaign", "attack", "attack_campaign", "advisory", "security_event",
        "security_issue", "malware_campaign", "threat", "data_stolen"
    )):
        score += 30
    elif any(ph in ftype for ph in ("impact",)):
        score += 15
    elif any(ph in ftype for ph in ("cve", "identifier")):
        score -= 50

    # Specificity boost: technical vector & attack mechanism keywords
    if any(k in val_lower for k in (
        "lạm dụng", "esc1", "esc8", "chiếm quyền", "rce", "lpe", "bypass", "leo thang", "tiến tới",
        "mạo danh", "giả mạo", "lợi dụng", "cài cắm", "đặc quyền", "chứng chỉ", "phishing", "backdoor", "c2", "mở rộng kiểm soát",
        "thực thi mã", "thực thi lệnh", "memory corruption", "tràn bộ nhớ", "tràn bộ đệm",
        "buffer overflow", "heap overflow", "lỗ hổng nghiêm trọng", "zero-day", "xâm nhập",
        "tiêm mã", "chèn mã", "remote code execution", "xác thực", "toàn vẹn",
        "chèn gói", "lưu lượng", "giao thức", "mã hóa", "cửa sau", "roaming", "điều khiển"
    )):
        score += 30

    # Reward causality, exploit mechanism, and consequence explanations
    if any(k in val_lower for k in (
        "từ đó", "dẫn đến", "nhằm", "khiến", "tiến tới", "để xin", "để khiến",
        "cho phép", "tạo điều kiện", "giúp kẻ tấn công", "tạo cơ hội", "để lừa", "để phát tán"
    )):
        score += 15

    # Substantive sentence boost: combines technical action with consequence/impact
    has_action = any(k in val_lower for k in (
        "lạm dụng", "khai thác", "tấn công", "mạo danh", "giả mạo", "lợi dụng", "cài cắm",
        "phishing", "thực thi", "rce", "esc1", "esc8", "lỗ hổng", "memory corruption",
        "tràn bộ nhớ", "tràn bộ đệm", "overflow", "xâm nhập", "bypass", "xác thực", "chèn", "bỏ qua"
    ))
    has_impact = any(k in val_lower for k in (
        "chiếm quyền", "kiểm soát", "mở rộng", "đánh cắp", "từ đó", "dẫn đến", "tiến tới",
        "truy cập trái phép", "leo thang", "thực thi mã", "thực thi lệnh", "memory corruption",
        "lộ lọt", "rò rỉ", "tống tiền", "mã hóa", "toàn vẹn", "tác động", "chiếm đoạt", "chạy infostealer", "lừa"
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
        if entities and len(val) < 60:
            return -100
        score -= 40

    if ftype == "patch" and len(val) < 65 and not _CVE_REGEX.search(val):
        score -= 25

    if 60 <= len(val) <= 220:
        score += 25
    elif 30 <= len(val) < 60:
        score += 10
    elif len(val) > 280:
        score -= 15

    return score


def extract_candidate_summary_sentences(facts: list[dict[str, Any]]) -> list[str]:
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
        if not val or not is_complete_statement(val):
            continue
        if any(pt in ftype for pt in preferred_types):
            if val not in candidate_sentences:
                candidate_sentences.append(val)

    if not candidate_sentences:
        for f in facts:
            val = str(f.get("value", "")).strip()
            if is_complete_statement(val) and val not in candidate_sentences:
                candidate_sentences.append(val)

    return candidate_sentences


def build_service_summary(
    rule_label: str,
    targets: list[str],
    products: list[str],
) -> str:
    clean_products = [clean_product_name(p) for p in products]
    prod_str = ", ".join(clean_products[:2])
    tgt_str = ", ".join(targets[:2])
    if prod_str and tgt_str:
        return f"Dịch vụ {prod_str} ghi nhận phản ánh {tgt_str}."
    if prod_str:
        return f"Dịch vụ {prod_str} ghi nhận sự cố hoặc phản ánh gián đoạn dịch vụ."
    if tgt_str:
        return f"Ghi nhận phản ánh chất lượng dịch vụ / sự cố liên quan đến {tgt_str}."
    return f"Ghi nhận phản ánh chất lượng dịch vụ MB Bank liên quan đến {rule_label}."


def join_naturally(values: list[str]) -> str:
    if len(values) < 2:
        return "".join(values)
    return ", ".join(values[:-1]) + f" và {values[-1]}"


def format_actor(actor: str | None, capitalize: bool = True) -> str:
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


def build_fallback_summary(  # noqa: C901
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
        return build_service_summary(rule_label, targets, products)

    clean_products = dedup_product_names(products)
    ev_lower = rule_label.lower()
    cve_str = join_naturally(cves[:2])
    prod_str = join_naturally(clean_products[:2])
    tgt_str = join_naturally(targets[:2])
    mal_str = join_naturally((malware or [])[:2])

    if threat_actor and mal_str:
        target_clause = f" nhằm vào {tgt_str}" if tgt_str else ""
        prod_clause = f" trên {prod_str}" if prod_str else ""
        actor_str = format_actor(threat_actor, capitalize=True)
        return f"{actor_str} sử dụng mã độc {mal_str}{prod_clause}{target_clause}."

    if mal_str:
        target_clause = f" nhằm vào {tgt_str}" if tgt_str else ""
        prod_clause = f" ảnh hưởng đến {prod_str}" if prod_str else ""
        return f"Phát hiện dòng mã độc mới {mal_str}{prod_clause}{target_clause}."

    if cve_str and prod_str:
        if threat_actor:
            target_clause = f" nhằm vào {tgt_str}" if tgt_str else ""
            actor_str = format_actor(threat_actor, capitalize=True)
            return f"{actor_str} đã khai thác các lỗ hổng {cve_str} trên {prod_str}{target_clause}."
        return f"Lỗ hổng bảo mật {cve_str} ảnh hưởng đến {prod_str}."
    if cve_str:
        if threat_actor:
            actor_str = format_actor(threat_actor, capitalize=False)
            return f"Lỗ hổng mới {cve_str} bị {actor_str} khai thác."
        return f"Phát hiện lỗ hổng bảo mật mới {cve_str}."
    if threat_actor and tgt_str:
        target_info = f", {prod_str}" if prod_str else ""
        actor_str = format_actor(threat_actor, capitalize=True)
        return f"{actor_str} tấn công vào {tgt_str}{target_info}."
    if threat_actor:
        target_info = f" nhắm vào {prod_str}" if prod_str else ""
        actor_str = format_actor(threat_actor, capitalize=False)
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


def _is_usable_summary_text(raw: str) -> bool:
    if len(raw) < 20:
        return False
    low = raw.lower()
    if any(low.startswith(rec) for rec in _RECOMMENDATION_STARTS):
        return False
    if low.startswith(("ghi nhận sự việc", "cảnh báo nguy cơ", "cập nhật diễn biến")):
        return False
    return True


def combine_incident_summaries(  # noqa: C901
    summaries_desc: list[str],
    entities: Iterable[str] | None = None,
) -> str | None:
    """Select or combine root context summary with newest update summary across observations.

    ``summaries_desc`` is ordered newest-first (index 0 = latest, index -1 = earliest/origin).
    """
    valid: list[str] = []
    seen_low: set[str] = set()
    for raw in summaries_desc:
        cleaned = str(raw or "").strip()
        if not _is_usable_summary_text(cleaned):
            continue
        norm = cleaned.rstrip(".").strip().lower()
        if norm not in seen_low:
            seen_low.add(norm)
            valid.append(cleaned)
    if not valid:
        return None
    if len(valid) == 1:
        return valid[0]

    entity_tokens = [
        str(e).strip().lower()
        for e in (entities or ())
        if isinstance(e, str) and len(str(e).strip()) >= 3 and str(e).strip().lower() not in ("chưa rõ", "unknown", "none")
    ]

    def _score(text: str, idx: int) -> int:
        low = text.lower()
        score = 0
        if _CVE_REGEX.search(text):
            score += 25
        for tok in entity_tokens:
            for part in tok.split(";"):
                p = part.strip()
                if len(p) >= 3 and p in low:
                    score += 10
                    break
        if 60 <= len(text) <= 240:
            score += 15
        elif len(text) < 55:
            score -= 15
        if not any(low.startswith(p) for p in (*_ANAPHORIC_STARTS, "cập nhật", "theo cập nhật", "bản vá")):
            score += 10
        if idx == len(valid) - 1:
            score += 5
        return score

    scored = [(_score(text, idx), idx, text) for idx, text in enumerate(valid)]
    # Pick highest score; on tie prefer earlier/origin index (larger idx)
    _, anchor_idx, anchor = max(scored, key=lambda item: (item[0], item[1]))
    latest = valid[0]
    if anchor_idx != 0:
        anchor_clean = anchor.rstrip(".").strip()
        latest_clean = latest.rstrip(".").strip()
        if (
            latest_clean.lower() not in anchor_clean.lower()
            and anchor_clean.lower() not in latest_clean.lower()
        ):
            combined = f"{anchor_clean} (Cập nhật: {latest_clean})."
            if len(combined) <= 320:
                return combined
    return anchor


def extract_llm_summary(features_list: list[dict[str, Any]] | None) -> str | None:
    """Return a context-preserving LLM-authored summary across observation feature payloads."""
    if not features_list:
        return None
    raw_summaries: list[str] = []
    entities: list[str] = []
    for feat in features_list:
        if not isinstance(feat, dict):
            continue
        raw = str(feat.get("summary") or "").strip()
        if raw:
            raw_summaries.append(raw)
        for key in ("identifiers", "actors", "malware", "vendors_products", "victims"):
            vals = feat.get(key)
            if isinstance(vals, (list, tuple)):
                entities.extend(str(v) for v in vals if v)
    return combine_incident_summaries(raw_summaries, entities)


def derive_quick_summary(  # noqa: C901
    rule_label: str,
    facts: list[dict[str, Any]],
    threat_actor: str | None,
    targets: list[str],
    cves: list[str],
    products: list[str],
    is_service: bool = False,
    is_sni: bool = False,
    malware: list[str] | None = None,
    llm_summary: str | None = None,
) -> str:
    """Produce 1-2 concise, high-value summary sentences, preferring LLM-authored summary."""
    if is_service or is_sni:
        return build_service_summary(rule_label, targets, products)

    clean_llm = str(llm_summary or "").strip()
    if len(clean_llm) >= 20:
        clean_llm_low = clean_llm.lower()
        if not any(clean_llm_low.startswith(rec) for rec in _RECOMMENDATION_STARTS):
            trimmed = clean_llm.rstrip(".")
            if len(trimmed) > 320:
                trimmed = trimmed[:317].rsplit(" ", 1)[0] + "..."
            return f"{trimmed}."

    clean_products = [clean_product_name(p) for p in products]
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
        if val and ftype not in _NON_SUMMARY_VALUE_ONLY_TYPES and ftype not in _NON_SUMMARY_ALL_FACT_TYPES:
            candidates.append(val)
        ev_list = f.get("evidence", [])
        if isinstance(ev_list, (list, tuple)):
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
            score = evaluate_fact_score(cand, ftype, entities)
            if score > -60:
                scored_facts.append((score, cand))

    scored_facts.sort(key=lambda item: item[0], reverse=True)
    if scored_facts and scored_facts[0][0] >= 15:
        best_sentence = scored_facts[0][1].rstrip(".")
        if len(best_sentence) > 220:
            best_sentence = best_sentence[:217].rsplit(" ", 1)[0] + "..."
        return f"{best_sentence}."

    return build_fallback_summary(
        rule_label,
        threat_actor,
        targets,
        cves,
        products,
        is_service=is_service,
        is_sni=is_sni,
        malware=malware,
    )


# Backward-compatible aliases for existing internal callers and tests
_CVE_REGEX = _CVE_REGEX
_is_invalid_product_name = is_invalid_product_name
_clean_threat_actor = clean_threat_actor
_clean_product_name = clean_product_name
_dedup_product_names = dedup_product_names
_extract_incident_entities = extract_incident_entities
_is_complete_statement = is_complete_statement
_evaluate_fact_score = evaluate_fact_score
_build_service_summary = build_service_summary
_build_sni_summary = build_service_summary
_build_fallback_summary = build_fallback_summary
_derive_quick_summary = derive_quick_summary
_join_naturally = join_naturally
_format_actor = format_actor
_extract_candidate_summary_sentences = extract_candidate_summary_sentences
_extract_from_facts = extract_from_facts
_extract_from_features = extract_from_features
_extract_from_identity = extract_from_identity
_scan_cves = scan_cves
_load_catalog_vendors = load_catalog_vendors
