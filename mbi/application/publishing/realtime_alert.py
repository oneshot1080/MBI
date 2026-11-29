"""Unified Real-time Incident Publishing Use Case (Merging UC-02 & UC-03).

- When a new incident is confirmed -> Immediately broadcasts a clean, structured alert:
  * For Vulnerability: Loại sự kiện, Lỗ hổng/CVE, Loại lỗ hổng, Điểm CVSS, Tóm tắt.
  * For Malware/Campaign: Loại sự kiện, Mã độc, Tác nhân, Mục tiêu, Tóm tắt.
- When an existing incident receives an update -> Immediately broadcasts:
  * "Cập nhật: <Tóm tắt>"
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from html import escape as _html_escape
from pathlib import Path
from typing import Any, Sequence

from mbi.application.incidents import (
    _canonical_product_family,
    _exploitation_level,
    _remediation_level,
)
from mbi.application.publishing.ports import (
    AlertTrackerProtocol,
    CveEnrichment,
    TelegramNotifierProtocol,
)
from mbi.domain.incident_summary import (
    _DANGLING_STARTS,
    _derive_quick_summary,
    _extract_incident_entities,
    derive_quick_summary,
    extract_incident_entities,
    extract_llm_summary,
)
from mbi.domain.incident_summary import (
    dedupe_product_names as _dedupe_products,
)

logger = logging.getLogger("mbi.application.publishing.realtime_alert")

_STABLE_ID_SCAN_RE = re.compile(
    r"\b(?:CVE-\d{4}-\d{4,7}|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}"
    r"|PAN-SA-\d{4}-\d+|VMSA-\d{4}-\d+|FG-IR-\d{2}-\d+|CISCO-SA-[a-z0-9-]+)\b",
    re.IGNORECASE,
)
_CVE_YEAR_RE = re.compile(r"\bCVE-(\d{4})-\d+\b", re.IGNORECASE)
_STOP_TOKENS = frozenset({
    "các", "những", "của", "trong", "trên", "cho", "với", "được", "đang", "này",
    "một", "hai", "khi", "đến", "tới", "hoặc", "nhưng", "theo", "cũng", "như",
    "xem", "nguồn", "tin", "tức", "cập", "nhật", "ghi", "nhận", "sự", "kiện",
    "mới", "lỗ", "hổng", "loại", "điểm", "tóm", "tắt", "đối", "tượng", "ảnh",
    "hưởng", "rules", "matched", "the", "and", "for", "with", "from", "that",
})


def _content_tokens(text: str) -> set[str]:
    low = re.sub(r"[^\w\s-]", " ", (text or "").lower())
    return {t for t in low.split() if len(t) >= 3 and t not in _STOP_TOKENS}


def _token_coverage(candidate: str, reference: str) -> float:
    cand_toks = _content_tokens(candidate)
    if not cand_toks:
        return 1.0
    ref_toks = _content_tokens(reference)
    if not ref_toks:
        return 0.0
    return len(cand_toks & ref_toks) / len(cand_toks)


@dataclass(frozen=True, slots=True)
class RealtimeIncidentAlert:
    """Payload model for real-time incident notifications."""

    incident_id: str
    is_new: bool  # True: Ghi nhận sự kiện mới, False: Cập nhật sự kiện
    category: str  # "vulnerability" or "campaign"
    vuln_cve: str = "Chưa rõ"
    vuln_type: str = "Chưa rõ"
    cvss: str = "Chưa rõ"
    malware: str = "Chưa rõ"
    threat_actor: str = "Chưa rõ"
    targets: str = "Chưa rõ"
    rules_matched: str = "Chưa rõ"
    summary: str = ""
    source_link: str | None = None
    observed_at: str = ""
    is_kev: bool = False
    epss: str | None = None
    update_label: str = ""
    delta_points: tuple[str, ...] = ()
    fallback_new_alert: RealtimeIncidentAlert | None = None
    incident_age_hours: float = 0.0


_DELTA_ALLOWED_LABELS = frozenset({
    "Bản vá mới",
    "Khai thác thực tế",
    "Công bố PoC",
    "Định danh mới",
    "Quy kết tác nhân",
    "Mở rộng ảnh hưởng",
    "Chi tiết mới",
})
_HIGH_PRIORITY_LABELS = frozenset({"Khai thác thực tế", "Công bố PoC", "Bản vá mới"})
_DELTA_SYSTEM_PROMPT = (
    "Bạn là chuyên gia phân tích tình báo mối đe dọa (CTI) cho tổ chức tài chính.\n"
    "Nhiệm vụ: So sánh [CÁC TIN ĐÃ GỬI TELEGRAM TRƯỚC ĐÓ] với [THÔNG TIN MỚI THU ĐƯỢC] của cùng một sự cố, "
    "và CHỈ trích xuất phần thông tin MỚI (delta) chưa từng xuất hiện trong các tin đã gửi.\n"
    "Quy tắc nghiêm ngặt:\n"
    "1. KHÔNG lặp lại bối cảnh sự cố cũ (vì tin cập nhật sẽ reply trực tiếp vào tin gốc trên Telegram).\n"
    "2. Nếu tin mới chỉ diễn đạt lại (paraphrase) hoặc gộp lại những ý đã gửi trước đó mà không có dữ kiện kỹ thuật, "
    "bản vá, CVE, nạn nhân, mức độ khai thác hoặc hành động ứng phó mới đáng kể -> đặt has_new_info = false và delta_points = [].\n"
    "3. Nếu có thông tin mới thực sự -> đặt has_new_info = true, chọn 1 update_label phù hợp nhất trong: "
    "['Bản vá mới', 'Khai thác thực tế', 'Công bố PoC', 'Định danh mới', 'Quy kết tác nhân', 'Mở rộng ảnh hưởng', 'Chi tiết mới'], "
    "và viết 1 đến 3 gạch đầu dòng ngắn gọn bằng tiếng Việt vào delta_points (mỗi ý 1 câu súc tích, chỉ chứa thông tin mới).\n"
    "4. CHỈ xuất JSON hợp lệ theo schema: "
    '{"has_new_info": boolean, "update_label": string, "delta_points": [string]}. '
    "Không thêm markdown, không giải thích."
)


class PublishRealtimeIncidentAlertUseCase:
    """Unified Use Case for immediate incident alerts and updates."""

    @staticmethod
    def _extract_cvss(facts: list[dict[str, Any]]) -> str:
        for f in facts:
            v = str(f.get("value", ""))
            ev_list = f.get("evidence", [])
            ev = " ".join(str(x) for x in ev_list) if isinstance(ev_list, (list, tuple)) else str(ev_list)
            txt = f"{v} {ev}".lower()
            m = re.search(r"(?:cvss(?:\s*v\d+)?(?:\s*score)?\s*[:=]?\s*|\bcvss\s+)(\d+(?:\.\d+)?)", txt)
            if m:
                return m.group(1)
            m2 = re.search(r"\b(10\.0|[1-9]\.\d)\s*\/\s*10", txt)
            if m2:
                return m2.group(1)
        return "Chưa rõ"

    @staticmethod
    def _extract_vuln_type(facts: list[dict[str, Any]]) -> str:  # noqa: C901
        types: list[str] = []
        for f in facts:
            f_type = str(f.get("type", "")).lower()
            val = str(f.get("value", "")).strip()
            ev_list = f.get("evidence", [])
            ev = " ".join(str(x) for x in ev_list) if isinstance(ev_list, (list, tuple)) else str(ev_list)
            txt = f"{f_type} {val} {ev}".lower()
            matched_canonical = False

            # RCE
            if any(k in txt for k in ("rce", "remote code execution", "thực thi mã từ xa")):
                matched_canonical = True
                if "Thực thi mã từ xa" not in types:
                    types.append("Thực thi mã từ xa")

            # LPE
            if any(k in txt for k in ("lpe", "privilege escalation", "leo thang đặc quyền")):
                matched_canonical = True
                if "Leo thang đặc quyền" not in types:
                    types.append("Leo thang đặc quyền")

            # Authentication Bypass
            if any(k in txt for k in (
                "authentication_bypass", "skip re-authentication", "vượt qua xác thực",
                "bỏ qua xác thực", "chiếm đoạt xác thực", "lỗ hổng xác thực", "authentication flaw"
            )) or (("xác thực" in txt or "authentication" in txt) and ("không bảo đảm" in txt or "bypass" in txt or "roaming" in txt or "chiếm đoạt" in txt)):
                matched_canonical = True
                if "Vượt qua xác thực" not in types:
                    types.append("Vượt qua xác thực")

            # Weak Encryption / Backdoor
            if any(k in txt for k in ("weak_encryption", "mã hóa yếu", "backdoor", "cửa sau", "tea1", "tea4", "tea7")):
                matched_canonical = True
                if "Mã hóa yếu" not in types:
                    types.append("Mã hóa yếu")

            # Packet Injection / Spoofing
            if any(k in txt for k in ("spoofing", "giả mạo", "chèn gói", "chèn lưu lượng", "traffic injection", "packet injection")):
                matched_canonical = True
                if "Giả mạo danh tính và chèn gói tin" not in types:
                    types.append("Giả mạo danh tính và chèn gói tin")

            # Command Injection
            if any(k in txt for k in ("command injection", "os command injection", "chèn lệnh")):
                matched_canonical = True
                if "Chèn lệnh" not in types:
                    types.append("Chèn lệnh")

            # SQL Injection
            if any(k in txt for k in ("sql injection", "sqli")):
                matched_canonical = True
                if "SQL Injection" not in types:
                    types.append("SQL Injection")

            # DoS
            if any(k in txt for k in ("denial of service", "dos", "từ chối dịch vụ")):
                matched_canonical = True
                if "Từ chối dịch vụ" not in types:
                    types.append("Từ chối dịch vụ")

            # XSS
            if any(k in txt for k in ("xss", "cross-site scripting")):
                matched_canonical = True
                if "Cross-Site Scripting" not in types:
                    types.append("Cross-Site Scripting")

            # Memory Corruption
            if any(k in txt for k in ("memory corruption", "tràn bộ nhớ", "buffer overflow", "heap overflow")):
                matched_canonical = True
                if "Tràn bộ nhớ" not in types:
                    types.append("Tràn bộ nhớ")

            if not matched_canonical and "vulnerability_type" in f_type and val and len(val.split()) <= 5:
                if val not in types:
                    types.append(val)

        return ", ".join(types) if types else "Chưa rõ"

    @staticmethod
    def _extract_targets(facts: list[dict[str, Any]], extracted_targets: list[str], products: list[str]) -> str:
        if extracted_targets:
            return ", ".join(extracted_targets)
        cands: list[str] = []
        for f in facts:
            txt = f"{f.get('value', '')} {f.get('evidence', '')}".lower()
            if "đông nam á" in txt or "southeast asia" in txt:
                cands.append("Các chính phủ Đông Nam Á" if ("chính phủ" in txt or "government" in txt) else "Các tổ chức tại Đông Nam Á")
            if "trung á" in txt or "central asia" in txt:
                cands.append("Chính phủ các nước Trung Á")
            if "ukraine" in txt:
                cands.append("Các tổ chức và người dùng tại Ukraine")
            if "việt nam" in txt or "vietnam" in txt:
                cands.append("Cơ quan và tổ chức tại Việt Nam")
            if "microsoft teams" in txt or "teams" in txt:
                cands.append("Người dùng Microsoft Teams")
            if "ngân hàng" in txt or "banking" in txt or "tài chính" in txt:
                cands.append("Ngành tài chính và ngân hàng")
            if any(k in txt for k in ("scada", "đường sắt", "sân bay", "hạ tầng trọng yếu", "critical infrastructure")):
                cands.append("Hạ tầng trọng yếu, SCADA, đường sắt, sân bay")
        clean_prods = _dedupe_products(products)
        if clean_prods and cands:
            return f"{', '.join(clean_prods[:2])}, {cands[0]}"
        if cands:
            return ", ".join(dict.fromkeys(cands))
        if clean_prods:
            return ", ".join(clean_prods[:3])
        return "Chưa rõ"

    def evaluate_new_incident(
        self,
        incident_id: str,
        facts: list[dict[str, Any]],
        identities: list[str] | None = None,
        source_link: str | None = None,
        title: str | None = None,
        features_list: list[dict[str, Any]] | None = None,
        rules_matched: Sequence[str] | str | None = None,
        rule_categories: Mapping[str, str] | None = None,
    ) -> RealtimeIncidentAlert:
        """Evaluate a confirmed new incident and build a structured real-time alert."""
        actor, targets, cves, prods, ev_list, malware = extract_incident_entities(
            facts, identity_keys=identities, features_list=features_list
        )

        # Collect matched rules
        rule_list: list[str] = []
        if isinstance(rules_matched, str) and rules_matched:
            rule_list.append(rules_matched)
        elif isinstance(rules_matched, (list, tuple)):
            rule_list.extend(str(r) for r in rules_matched if r)

        if features_list:
            for feat in features_list:
                for r in feat.get("rules_matched", ()) or feat.get("matched_rule_ids", ()):
                    if r and str(r) not in rule_list:
                        rule_list.append(str(r))

        rule_label = ", ".join(rule_list) if rule_list else (title or "incident")
        llm_summary = extract_llm_summary(features_list)
        summary = derive_quick_summary(
            rule_label,
            facts,
            actor,
            targets,
            cves,
            prods,
            malware=malware,
            llm_summary=llm_summary,
        )

        _VULN_RULES = {
            "vulnerability",
            "vendor-bulletin",
            "rce-lpe-vulnerability",
            "popular-products",
            "technology-vendor-exposure",
            "software-supply-chain",
            "vendor-security-advisory",
            "microsoft-patch-tuesday",
            "zero-day",
            "exploited-in-the-wild",
            "banking-technology-exposure",
        }
        _CAMPAIGN_RULES = {
            "malware",
            "cyber-intrusion",
            "asia-malware",
            "novel-malware",
            "ransomware-leak-monitoring",
            "android-banking-malware",
            "major-cyber-intrusion",
        }
        categories = {
            rule_categories[r].casefold()
            for r in rule_list
            if rule_categories and r in rule_categories and rule_categories[r] in {"vulnerability", "campaign"}
        }
        has_vuln_rule = "vulnerability" in categories or any(r in _VULN_RULES for r in rule_list)
        has_campaign_rule = "campaign" in categories or any(r in _CAMPAIGN_RULES for r in rule_list)

        has_cve = bool(cves) or any("cve" in str(f.get("type", "")).lower() for f in facts)
        has_malware = bool(malware) or any(
            t in str(f.get("type", "")).lower()
            for t in ("malware", "ransomware", "trojan", "stealer", "botnet", "backdoor", "wiper")
            for f in facts
        )

        if not has_cve and (has_malware or bool(actor)):
            is_campaign = True
        elif has_vuln_rule and not has_campaign_rule:
            is_campaign = False
        elif has_campaign_rule and not has_vuln_rule:
            is_campaign = True
        else:
            is_campaign = has_malware or any(
                t in str(f.get("type", "")).lower()
                for t in ("campaign", "attack_campaign", "threat_actor")
                for f in facts
            )

        rules_str = ", ".join(rule_list) if rule_list else "Chưa rõ"

        if is_campaign:
            category = "campaign"
            malware_str = ", ".join(malware) if malware else "Chưa rõ"
            actor_str = actor if actor else "Chưa rõ"
            targets_str = self._extract_targets(facts, targets, prods)
            return RealtimeIncidentAlert(
                incident_id=incident_id,
                is_new=True,
                category=category,
                malware=malware_str,
                threat_actor=actor_str,
                targets=targets_str,
                rules_matched=rules_str,
                summary=summary,
                source_link=source_link,
                observed_at=datetime.now().isoformat(),
            )

        category = "vulnerability"
        clean_prods = _dedupe_products(prods)
        vuln_cve_str = ", ".join(cves) if cves else "Chưa rõ"
        targets_str = self._extract_targets(facts, targets, clean_prods)
        vuln_type_str = self._extract_vuln_type(facts)
        cvss_str = self._extract_cvss(facts)
        return RealtimeIncidentAlert(
            incident_id=incident_id,
            is_new=True,
            category=category,
            vuln_cve=vuln_cve_str,
            vuln_type=vuln_type_str,
            cvss=cvss_str,
            targets=targets_str,
            rules_matched=rules_str,
            summary=summary,
            source_link=source_link,
            observed_at=datetime.now().isoformat(),
        )

    @staticmethod
    def should_suppress_new_incident(
        alert: RealtimeIncidentAlert,
        *,
        facts: Sequence[Mapping[str, Any]] = (),
        reference_year: int | None = None,
    ) -> bool:
        """Return True when a 'new' incident is actually an old-CVE retrospective, EOL notice, or non-security noise."""
        ref_year = reference_year or datetime.now().year
        combined_text = " ".join(
            [alert.summary or "", *(str(f.get("value", "")) for f in facts)]
        )
        exp_lvl = _exploitation_level(combined_text)
        cve_years = [int(y) for y in _CVE_YEAR_RE.findall(alert.vuln_cve or "")]
        if cve_years and max(cve_years) <= (ref_year - 2) and not alert.is_kev and exp_lvl < 2:
            return True
        low_sum = (alert.summary or "").lower()
        if (
            alert.category == "vulnerability"
            and (not alert.vuln_cve or alert.vuln_cve == "Chưa rõ")
            and not alert.is_kev
            and exp_lvl < 2
        ):
            if any(
                marker in low_sum
                for marker in (
                    "ngừng hỗ trợ", "end-of-life", "end of life", "hết vòng đời",
                    "hallucination", "median 23 ngày", "khoảng trễ giữa lúc maintainer",
                )
            ):
                return True
        return False

    @staticmethod
    def _classify_update_delta(
        previous_facts: Sequence[Mapping[str, Any]],
        new_facts: Sequence[Mapping[str, Any]],
        published_texts: Sequence[str],
    ) -> tuple[str, set[str]]:
        """Determine the highest-priority material transition label and delta keywords."""
        prev_blob = " ".join(
            [*(str(f.get("value", "")) for f in previous_facts), *published_texts]
        )
        new_blob = " ".join(str(f.get("value", "")) for f in new_facts)
        prev_exp = max([0, *(_exploitation_level(str(f.get("value", ""))) for f in previous_facts), *(_exploitation_level(t) for t in published_texts)])
        new_exp = max([0, *(_exploitation_level(str(f.get("value", ""))) for f in new_facts)])
        prev_rem = max([0, *(_remediation_level(str(f.get("value", ""))) for f in previous_facts), *(_remediation_level(t) for t in published_texts)])
        new_rem = max([0, *(_remediation_level(str(f.get("value", "")) if str(f.get("type", "")).lower() in {"patch", "patch_released", "patch_status", "remediation", "security_update"} else "") for f in new_facts)])

        prev_ids = {m.upper() for m in _STABLE_ID_SCAN_RE.findall(prev_blob)}
        new_ids = {m.upper() for m in _STABLE_ID_SCAN_RE.findall(new_blob)} - prev_ids

        if new_exp >= 2 and new_exp > prev_exp:
            return ("Khai thác thực tế", {"khai thác", "exploited", "kev", "in-the-wild", "ngoài thực tế"})
        if new_exp == 1 and prev_exp == 0:
            return ("Công bố PoC", {"poc", "proof", "mã khai thác"})
        if new_rem >= 2 and prev_rem < 2:
            return ("Bản vá mới", {"vá", "patch", "hotfix", "khắc phục", "cập nhật", "phiên bản"})
        if new_ids and (previous_facts or published_texts):
            return ("Định danh mới", {i.lower() for i in new_ids})

        for f in new_facts:
            ft = str(f.get("type", "")).strip().lower()
            fv = str(f.get("value", "")).strip()
            if not fv:
                continue
            if ft in {"actors", "actor", "threat_actor", "attribution", "malware", "malware_family"}:
                if fv.lower() not in prev_blob.lower():
                    return ("Quy kết tác nhân", _content_tokens(fv))
            if ft in {"affected_product", "affected_products", "victims", "victim"}:
                fam = _canonical_product_family(fv)
                if fam and fam not in prev_blob.lower():
                    return ("Mở rộng ảnh hưởng", _content_tokens(fv))

        return ("", set())

    @staticmethod
    def _compose_delta_summary(
        raw_summary: str,
        previous_facts: Sequence[Mapping[str, Any]],
        new_facts: Sequence[Mapping[str, Any]],
        published_texts: Sequence[str],
        delta_keywords: set[str],
        subject_anchor: str,
    ) -> str:
        """Strip redundant background sentences and anchor subjectless fragments."""
        text = " ".join((raw_summary or "").split()).strip()
        prior_ref = " ".join([*(str(f.get("value", "")) for f in previous_facts), *published_texts])
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        if len(sentences) >= 2 and prior_ref.strip():
            novel_sentences = [
                s for s in sentences
                if _token_coverage(s, prior_ref) < 0.60
                or any(k in s.lower() for k in delta_keywords)
            ]
            if novel_sentences:
                text = " ".join(novel_sentences)

        # Anchor dangling / subjectless fragments (e.g. "PoC đã được công bố công khai.", "có thể bị khai thác qua mạng...")
        low = text.lower()
        is_dangling = (
            not text
            or (text[0].islower() and len(text.split()) < 18)
            or any(low.startswith(d) for d in _DANGLING_STARTS)
            or (len(text.split()) <= 9 and subject_anchor and subject_anchor.lower() not in low and not _STABLE_ID_SCAN_RE.search(text))
        )
        if is_dangling and subject_anchor:
            if not text:
                first_val = next((str(f.get("value", "")).strip() for f in new_facts if str(f.get("value", "")).strip()), "")
                text = f"{subject_anchor}: {first_val}" if first_val else subject_anchor
            elif text[0].islower():
                text = f"{subject_anchor} {text}"
            else:
                text = f"Đối với {subject_anchor}, {text[0].lower() + text[1:]}"
        return text

    def evaluate_update(
        self,
        incident_id: str,
        previous_facts: list[dict[str, Any]],
        new_facts: list[dict[str, Any]],
        identities: list[str] | None = None,
        source_link: str | None = None,
        title: str | None = None,
        features_list: list[dict[str, Any]] | None = None,
        *,
        published_texts: Sequence[str] | None = None,
        fallback_new_alert: RealtimeIncidentAlert | None = None,
        incident_age_hours: float = 0.0,
    ) -> RealtimeIncidentAlert | None:
        """Evaluate new facts on an existing incident and build a concise delta-only update alert."""
        if not new_facts:
            return None

        pub_list = [t for t in (published_texts or ()) if isinstance(t, str) and t.strip()]
        update_label, delta_keywords = self._classify_update_delta(previous_facts, new_facts, pub_list)

        actor, targets, cves, prods, ev_list, malware = _extract_incident_entities(
            new_facts, identity_keys=identities, features_list=features_list
        )
        llm_summary = extract_llm_summary(features_list)
        update_summary = _derive_quick_summary(
            title or "update",
            new_facts,
            actor,
            targets,
            cves,
            prods,
            malware=malware,
            llm_summary=llm_summary,
        )

        # Ensure update summary provides real technical/campaign intelligence rather than robotic boilerplate
        is_generic = (
            not update_summary
            or update_summary.startswith("Ghi nhận sự việc an toàn thông tin")
            or update_summary.startswith("Cảnh báo nguy cơ")
            or update_summary.startswith("Cập nhật diễn biến kỹ thuật mới")
        )
        if is_generic and (previous_facts or new_facts):
            combined_facts = [*new_facts, *previous_facts]
            c_actor, c_targets, c_cves, c_prods, _, c_mal = _extract_incident_entities(
                combined_facts, identity_keys=identities
            )
            context_summary = _derive_quick_summary(
                title or "incident",
                new_facts or combined_facts,
                actor or c_actor,
                list(dict.fromkeys([*targets, *c_targets])),
                list(dict.fromkeys([*cves, *c_cves])),
                list(dict.fromkeys([*prods, *c_prods])),
                malware=list(dict.fromkeys([*(malware or []), *(c_mal or [])])),
            )
            if context_summary and not context_summary.startswith("Ghi nhận sự việc"):
                update_summary = context_summary

        # Suppress redundant re-reporting when Telegram already published this information
        if pub_list:
            max_cov = max(_token_coverage(update_summary, pt) for pt in pub_list)
            if not update_label and max_cov >= 0.58:
                return None
            if max_cov >= 0.82:
                return None

        clean_prods = _dedupe_products(prods)
        subject_anchor = (
            cves[0]
            if cves
            else (malware[0] if malware else (actor or (clean_prods[0] if clean_prods else "")))
        )
        delta_summary = self._compose_delta_summary(
            update_summary,
            previous_facts,
            new_facts,
            pub_list,
            delta_keywords,
            subject_anchor,
        )

        return RealtimeIncidentAlert(
            incident_id=incident_id,
            is_new=False,
            category="update",
            summary=delta_summary,
            source_link=source_link,
            observed_at=datetime.now().isoformat(),
            update_label=update_label,
            fallback_new_alert=fallback_new_alert,
            incident_age_hours=incident_age_hours,
        )

    async def refine_update_with_llm(  # noqa: C901
        self,
        alert: RealtimeIncidentAlert,
        *,
        published_texts: Sequence[str],
        new_facts: Sequence[Mapping[str, Any]],
        raw_new_summary: str,
        complete_json: Callable[[str, str], Awaitable[Mapping[str, Any] | None]],
    ) -> RealtimeIncidentAlert | None:
        """Use a lightweight LLM diff against prior Telegram messages to emit delta-only bullets.

        Returns None when the LLM confirms no meaningful new information (paraphrase/duplicate).
        Falls back to the original deterministic alert on any LLM error or malformed output.
        """
        pub_list = [t.strip() for t in published_texts if isinstance(t, str) and t.strip()]
        if not pub_list or alert.is_new:
            return alert

        history_chunks: list[str] = []
        budget = 2600
        for idx, text in enumerate(pub_list[-5:], start=1):
            clipped = text[:800]
            if len(clipped) > budget and history_chunks:
                break
            history_chunks.append(f"[{idx}] {clipped}")
            budget -= len(clipped)

        facts_lines = [
            f"- {str(f.get('type', '')).strip()}: {str(f.get('value', '')).strip()}"
            for f in new_facts
            if str(f.get("value", "")).strip()
        ][:12]
        user_parts = [
            "[CÁC TIN ĐÃ GỬI TELEGRAM TRƯỚC ĐÓ]\n" + "\n\n".join(history_chunks),
            "[THÔNG TIN MỚI THU ĐƯỢC]",
        ]
        if raw_new_summary.strip():
            user_parts.append(f"Tóm tắt tin mới: {raw_new_summary.strip()[:1200]}")
        if facts_lines:
            user_parts.append("Các dữ kiện mới trích xuất:\n" + "\n".join(facts_lines))
        user_content = "\n\n".join(user_parts)

        try:
            result = await complete_json(_DELTA_SYSTEM_PROMPT, user_content)
        except Exception as exc:
            logger.warning(
                "[realtime_alert] LLM delta refinement failed for %s, falling back to deterministic: %s",
                alert.incident_id,
                exc,
            )
            return alert

        if not isinstance(result, Mapping):
            return alert

        has_new = result.get("has_new_info")
        if has_new is False:
            logger.info(
                "[realtime_alert] Suppressed redundant update for %s (LLM confirmed no new info)",
                alert.incident_id,
            )
            return None

        raw_points = result.get("delta_points")
        if not isinstance(raw_points, list):
            return alert

        clean_points: list[str] = []
        for item in raw_points:
            if not isinstance(item, str):
                continue
            cleaned = re.sub(r"^[\s•\-*]+", "", " ".join(item.split())).strip()
            if cleaned and cleaned not in clean_points:
                clean_points.append(cleaned[:260])
            if len(clean_points) >= 3:
                break

        if not clean_points:
            return None if has_new is False else alert

        raw_label = str(result.get("update_label", "")).strip()
        llm_label = raw_label if raw_label in _DELTA_ALLOWED_LABELS else ""
        if alert.update_label in _HIGH_PRIORITY_LABELS:
            final_label = alert.update_label
        elif llm_label:
            final_label = llm_label
        else:
            final_label = alert.update_label

        return replace(
            alert,
            update_label=final_label,
            delta_points=tuple(clean_points),
            summary="; ".join(clean_points),
        )

    @staticmethod
    def apply_enrichment(  # noqa: C901
        alert: RealtimeIncidentAlert,
        enrichments: Mapping[str, CveEnrichment],
    ) -> RealtimeIncidentAlert:
        """Backfill missing CVSS/vuln_type and attach KEV/EPSS signals from authoritative feeds."""
        if not enrichments or not alert.is_new or alert.category != "vulnerability":
            return alert

        best_cvss_num = -1.0
        best_cvss_str: str | None = None
        vuln_types: list[str] = []
        is_kev = alert.is_kev
        max_epss: float | None = None

        for item in enrichments.values():
            if item.cvss_score:
                try:
                    num = float(item.cvss_score)
                    if num > best_cvss_num:
                        best_cvss_num = num
                        best_cvss_str = (
                            f"{item.cvss_score} ({item.cvss_version})"
                            if item.cvss_version
                            else item.cvss_score
                        )
                except ValueError:
                    pass
            if item.vuln_type:
                for part in item.vuln_type.split(","):
                    clean = part.strip()
                    if clean and clean not in vuln_types:
                        vuln_types.append(clean)
            if item.is_kev:
                is_kev = True
            if item.epss_score is not None and (max_epss is None or item.epss_score > max_epss):
                max_epss = item.epss_score

        new_cvss = alert.cvss
        if best_cvss_str:
            if not new_cvss or new_cvss == "Chưa rõ":
                new_cvss = best_cvss_str
            else:
                try:
                    existing_num = float(re.search(r"\d+(?:\.\d+)?", new_cvss).group(0))  # type: ignore[union-attr]
                    if best_cvss_num > existing_num:
                        new_cvss = best_cvss_str
                except (AttributeError, ValueError):
                    pass

        new_vtype = alert.vuln_type
        if (not new_vtype or new_vtype == "Chưa rõ") and vuln_types:
            new_vtype = ", ".join(vuln_types[:2])

        new_epss = alert.epss
        if max_epss is not None and max_epss >= 0.001:
            new_epss = f"{max_epss * 100:.1f}%"

        if (
            new_cvss == alert.cvss
            and new_vtype == alert.vuln_type
            and is_kev == alert.is_kev
            and new_epss == alert.epss
        ):
            return alert

        return replace(
            alert,
            cvss=new_cvss,
            vuln_type=new_vtype,
            is_kev=is_kev,
            epss=new_epss,
        )

    def render_html(self, alert: RealtimeIncidentAlert) -> str:
        """Render alert into clean, human-readable Telegram HTML without heavy tables."""
        source_html = f"\n\n<a href='{alert.source_link}'>Xem nguồn tin tức</a>" if alert.source_link else ""

        # Case 1: Incident Update -> Delta-only bullets (preferred) or concise fallback summary
        if not alert.is_new:
            if alert.delta_points:
                header = (
                    f"<b>Cập nhật</b> [{_html_escape(alert.update_label)}]"
                    if alert.update_label
                    else "<b>Cập nhật</b>"
                )
                bullets = "\n".join(f"• {_html_escape(point)}" for point in alert.delta_points)
                return f"{header}\n{bullets}{source_html}"
            prefix = f"<b>Cập nhật:</b> [{alert.update_label}]" if alert.update_label else "<b>Cập nhật:</b>"
            return f"{prefix} {alert.summary}{source_html}"

        # Case 2: New Incident - Vulnerability
        if alert.category == "vulnerability":
            lines = [
                "<b>Ghi nhận sự kiện mới</b>",
                "• <b>Loại sự kiện:</b> Lỗ hổng",
                f"• <b>Lỗ hổng / CVE:</b> {alert.vuln_cve or 'Chưa rõ'}",
                f"• <b>Loại lỗ hổng:</b> {alert.vuln_type or 'Chưa rõ'}",
            ]
            if alert.targets and alert.targets != "Chưa rõ":
                lines.append(f"• <b>Đối tượng ảnh hưởng:</b> {alert.targets}")
            cvss_line = f"• <b>Điểm CVSS:</b> {alert.cvss or 'Chưa rõ'}"
            if alert.epss:
                cvss_line += f" | <b>EPSS:</b> {alert.epss}"
            lines.append(cvss_line)
            if alert.is_kev:
                lines.append("• <b>Trạng thái khai thác:</b> CISA KEV (Đã khai thác ngoài thực tế)")
            if alert.rules_matched and alert.rules_matched != "Chưa rõ":
                lines.append(f"• <b>Rules matched:</b> {alert.rules_matched}")
            lines.append(f"• <b>Tóm tắt:</b> {alert.summary}")
            return "\n".join(lines) + source_html

        # Case 3: New Incident - Malware / Attack Campaign
        lines = [
            "<b>Ghi nhận sự kiện mới</b>",
            "• <b>Loại sự kiện:</b> Mã độc / Chiến dịch tấn công",
            f"• <b>Mã độc:</b> {alert.malware}",
            f"• <b>Tác nhân:</b> {alert.threat_actor}",
            f"• <b>Mục tiêu:</b> {alert.targets}",
        ]
        if alert.rules_matched and alert.rules_matched != "Chưa rõ":
            lines.append(f"• <b>Rules matched:</b> {alert.rules_matched}")
        lines.append(f"• <b>Tóm tắt:</b> {alert.summary}")
        return "\n".join(lines) + source_html

    async def execute(
        self,
        alert: RealtimeIncidentAlert,
        notifier: TelegramNotifierProtocol,
        *,
        reply_to_message_id: int | None = None,
        tracker: AlertTrackerProtocol | None = None,
    ) -> bool:
        """Broadcast alert to Telegram destination, replying to initial alert if update."""
        if not alert.is_new and reply_to_message_id is None and tracker is not None:
            raw_reply = tracker.get_initial_alert_message_id(alert.incident_id)
            if isinstance(raw_reply, int) and raw_reply > 0:
                reply_to_message_id = raw_reply
            elif isinstance(getattr(tracker, "db_path", None), Path):
                # Root incident was never published to Telegram: never emit a dangling orphan "Cập nhật:".
                # Suppress stale minor updates (>7d); promote recent/critical updates to a full contextual root card.
                if (
                    alert.incident_age_hours > 168.0
                    and alert.update_label != "Khai thác thực tế"
                    and not alert.is_kev
                ):
                    logger.info(
                        "[realtime_alert] Suppressed orphan update on stale unalerted incident %s (age=%.1fh)",
                        alert.incident_id,
                        alert.incident_age_hours,
                    )
                    return False
                if alert.fallback_new_alert is not None:
                    alert = alert.fallback_new_alert

        html_text = self.render_html(alert)
        try:
            msg_id = await notifier.send_html(html_text, reply_to_message_id=reply_to_message_id)
        except TypeError:
            msg_id = await notifier.send_html(html_text)

        if msg_id > 0 and tracker is not None:
            alert_type = "new" if alert.is_new else "update"
            chat_id = str(getattr(notifier, "destination_chat", "") or "")
            try:
                tracker.record_alert(
                    alert.incident_id,
                    msg_id,
                    alert_type=alert_type,
                    chat_id=chat_id,
                    reply_to_message_id=reply_to_message_id,
                    title=(alert.summary or "")[:160],
                    content_html=html_text,
                )
            except TypeError:
                tracker.record_alert(
                    alert.incident_id,
                    msg_id,
                    alert_type=alert_type,
                )

        logger.info(
            "[realtime_alert] Published alert for %s (is_new=%s, category=%s, msg_id=%s, reply_to=%s)",
            alert.incident_id,
            alert.is_new,
            alert.category,
            msg_id,
            reply_to_message_id,
        )
        return msg_id > 0

    publish = execute


__all__ = [
    "RealtimeIncidentAlert",
    "PublishRealtimeIncidentAlertUseCase",
]
