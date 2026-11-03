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
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Sequence

from mbi.application.publishing.ports import AlertTrackerProtocol, TelegramNotifierProtocol
from ui._lib.incident_feed import _clean_product_name, _derive_quick_summary, _extract_incident_entities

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


class PublishRealtimeIncidentAlertUseCase:
    """Unified Use Case for immediate incident alerts and updates."""

    @staticmethod
    def _extract_cvss(facts: list[dict[str, Any]]) -> str:
        for f in facts:
            v = str(f.get("value", ""))
            ev = str(f.get("evidence", ""))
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
            ev = str(f.get("evidence", "")).strip()
            if "vulnerability_type" in f_type and val and val not in types:
                types.append(val)
            txt = f"{val} {ev}".lower()
            if "rce" in txt or "remote code execution" in txt or "thực thi mã từ xa" in txt:
                if "Thực thi mã từ xa (RCE)" not in types:
                    types.append("Thực thi mã từ xa (RCE)")
            if "lpe" in txt or "privilege escalation" in txt or "leo thang đặc quyền" in txt:
                if "Leo thang đặc quyền (LPE)" not in types:
                    types.append("Leo thang đặc quyền (LPE)")
            if "bypass" in txt or "vượt qua xác thực" in txt:
                if "Vượt qua xác thực (Bypass)" not in types:
                    types.append("Vượt qua xác thực (Bypass)")
            if "sql injection" in txt or "sqli" in txt:
                if "SQL Injection" not in types:
                    types.append("SQL Injection")
            if "denial of service" in txt or "dos" in txt or "từ chối dịch vụ" in txt:
                if "Từ chối dịch vụ (DoS)" not in types:
                    types.append("Từ chối dịch vụ (DoS)")
            if "xss" in txt or "cross-site scripting" in txt:
                if "Cross-Site Scripting (XSS)" not in types:
                    types.append("Cross-Site Scripting (XSS)")
        return ", ".join(types) if types else "Chưa rõ"

    @staticmethod
    def _extract_targets(facts: list[dict[str, Any]], extracted_targets: list[str], products: list[str]) -> str:
        if extracted_targets:
            return ", ".join(extracted_targets)
        cands: list[str] = []
        for f in facts:
            txt = f"{f.get('value', '')} {f.get('evidence', '')}".lower()
            if "trung á" in txt or "central asia" in txt:
                cands.append("Chính phủ các nước Trung Á")
            if "ukraine" in txt:
                cands.append("Các tổ chức / người dùng tại Ukraine")
            if "việt nam" in txt or "vietnam" in txt:
                cands.append("Cơ quan / tổ chức tại Việt Nam")
            if "microsoft teams" in txt or "teams" in txt:
                cands.append("Người dùng Microsoft Teams")
            if "ngân hàng" in txt or "banking" in txt or "tài chính" in txt:
                cands.append("Ngành tài chính & Ngân hàng")
        if cands:
            return ", ".join(dict.fromkeys(cands))
        if products:
            return ", ".join(products[:2])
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
        actor, targets, cves, prods, ev_list, malware = _extract_incident_entities(
            facts, identity_keys=identities, features_list=features_list
        )
        summary = _derive_quick_summary(
            title or "incident",
            facts,
            actor,
            targets,
            cves,
            prods,
            malware=malware,
        )

        has_cve = bool(cves) or any("cve" in str(f.get("type", "")).lower() for f in facts)
        has_malware = bool(malware) or any(
            t in str(f.get("type", "")).lower()
            for t in ("malware", "ransomware", "trojan", "stealer", "botnet", "backdoor", "wiper")
            for f in facts
        )
        is_campaign = (not has_cve and bool(malware or actor)) or has_malware or any(
            t in str(f.get("type", "")).lower()
            for t in ("campaign", "attack_campaign", "threat_actor")
            for f in facts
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
        if cves:
            vuln_cve_str = ", ".join(cves)
        elif prods:
            clean_prods = list(dict.fromkeys(_clean_product_name(p) for p in prods))
            vuln_cve_str = ", ".join(clean_prods[:2])
        else:
            vuln_cve_str = "Chưa rõ"
        vuln_type_str = self._extract_vuln_type(facts)
        cvss_str = self._extract_cvss(facts)
        return RealtimeIncidentAlert(
            incident_id=incident_id,
            is_new=True,
            category=category,
            vuln_cve=vuln_cve_str,
            vuln_type=vuln_type_str,
            cvss=cvss_str,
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
    ) -> RealtimeIncidentAlert | None:
        """Evaluate new facts on an existing incident and build a concise update alert."""
        if not new_facts and not previous_facts:
            return None

        actor, targets, cves, prods, ev_list, malware = _extract_incident_entities(
            new_facts, identity_keys=identities
        )
        update_summary = _derive_quick_summary(
            title or "update",
            new_facts,
            actor,
            targets,
            cves,
            prods,
            malware=malware,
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

    def render_html(self, alert: RealtimeIncidentAlert) -> str:
        """Render alert into clean, human-readable Telegram HTML without heavy tables."""
        source_html = f"\n\n<a href='{alert.source_link}'>Xem nguồn tin tức</a>" if alert.source_link else ""

        # Case 1: Incident Update -> "Cập nhật: <summary>"
        if not alert.is_new:
            return f"🔄 <b>Cập nhật:</b> {alert.summary}{source_html}"

        # Case 2: New Incident - Vulnerability
        if alert.category == "vulnerability":
            lines = [
                "🚨 <b>Ghi nhận sự kiện mới</b>",
                "• <b>Loại sự kiện:</b> Lỗ hổng",
            ]
            if alert.vuln_cve and alert.vuln_cve != "Chưa rõ":
                lines.append(f"• <b>Lỗ hổng / CVE:</b> {alert.vuln_cve}")
            lines.append(f"• <b>Loại lỗ hổng:</b> {alert.vuln_type}")
            lines.append(f"• <b>Điểm CVSS:</b> {alert.cvss}")
            if alert.rules_matched and alert.rules_matched != "Chưa rõ":
                lines.append(f"• <b>Rules matched:</b> {alert.rules_matched}")
            lines.append(f"• <b>Tóm tắt:</b> {alert.summary}")
            return "\n".join(lines) + source_html

        # Case 3: New Incident - Malware / Attack Campaign
        lines = [
            "👾 <b>Ghi nhận sự kiện mới</b>",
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
            tracker.record_alert(
                alert.incident_id,
                msg_id,
                alert_type="new" if alert.is_new else "update",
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
