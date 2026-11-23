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
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Sequence

from mbi.application.publishing.ports import (
    AlertTrackerProtocol,
    CveEnrichment,
    TelegramNotifierProtocol,
)
from mbi.domain.incident_summary import (
    _clean_product_name,
    _derive_quick_summary,
    _extract_incident_entities,
    _is_invalid_product_name,
    dedupe_product_names as _dedupe_products,
    derive_quick_summary,
    extract_incident_entities,
    extract_llm_summary,
)

logger = logging.getLogger("mbi.application.publishing.realtime_alert")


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
    def _extract_vuln_type(facts: list[dict[str, Any]]) -> str:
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
            "rce-lpe-vulnerability",
            "popular-products",
            "technology-vendor-exposure",
            "software-supply-chain",
            "vendor-security-advisory",
            "microsoft-patch-tuesday",
            "zero-day",
            "banking-technology-exposure",
        }
        _CAMPAIGN_RULES = {
            "asia-malware",
            "novel-malware",
            "ransomware-leak-monitoring",
            "android-banking-malware",
        }
        has_vuln_rule = any(r in _VULN_RULES for r in rule_list)
        has_campaign_rule = any(r in _CAMPAIGN_RULES for r in rule_list)

        has_cve = bool(cves) or any("cve" in str(f.get("type", "")).lower() for f in facts)
        has_malware = bool(malware) or any(
            t in str(f.get("type", "")).lower()
            for t in ("malware", "ransomware", "trojan", "stealer", "botnet", "backdoor", "wiper")
            for f in facts
        )

        if has_vuln_rule and not has_campaign_rule:
            is_campaign = False
        elif has_campaign_rule and not has_vuln_rule:
            is_campaign = True
        else:
            is_campaign = (not has_cve and bool(malware or actor)) or has_malware or any(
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

    def evaluate_update(
        self,
        incident_id: str,
        previous_facts: list[dict[str, Any]],
        new_facts: list[dict[str, Any]],
        identities: list[str] | None = None,
        source_link: str | None = None,
        title: str | None = None,
        features_list: list[dict[str, Any]] | None = None,
    ) -> RealtimeIncidentAlert | None:
        """Evaluate new facts on an existing incident and build a concise update alert."""
        if not new_facts and not previous_facts:
            return None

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
                combined_facts,
                actor or c_actor,
                list(dict.fromkeys([*targets, *c_targets])),
                list(dict.fromkeys([*cves, *c_cves])),
                list(dict.fromkeys([*prods, *c_prods])),
                malware=list(dict.fromkeys([*(malware or []), *(c_mal or [])])),
            )
            if context_summary and not context_summary.startswith("Ghi nhận sự việc"):
                update_summary = context_summary

        return RealtimeIncidentAlert(
            incident_id=incident_id,
            is_new=False,
            category="update",
            summary=update_summary,
            source_link=source_link,
            observed_at=datetime.now().isoformat(),
        )

    @staticmethod
    def apply_enrichment(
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

        # Case 1: Incident Update -> "Cập nhật: <summary>"
        if not alert.is_new:
            return f"<b>Cập nhật:</b> {alert.summary}{source_html}"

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
            reply_to_message_id = tracker.get_initial_alert_message_id(alert.incident_id)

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
