"""Use Case 3: PublishEmergencyAlertUseCase.

Instantly broadcasts Flash Alerts via Telegram for:
1. Critical severity vulnerabilities (CVSS >= 9.0 or active in-the-wild exploitation)
2. Attacks, campaigns, or malware explicitly targeting the Vietnamese Government,
   State agencies, or National Critical Infrastructure.
"""

from __future__ import annotations

import logging
from datetime import datetime

from .models import EmergencyAlert
from .ports import TelegramNotifierProtocol

logger = logging.getLogger(__name__)

def _load_vietnam_targets() -> tuple[str, ...]:
    targets = [
        "vietnam",
        "việt nam",
        "vietnamese",
        ".gov.vn",
        "chính phủ",
        "nhà nước",
        "cơ quan nhà nước",
        "bộ công an",
        "bộ quốc phòng",
        "bộ thông tin",
        "bộ tài chính",
        "ngân hàng nhà nước",
        "vncert",
        "evn",
        "tập đoàn điện lực",
        "petrovietnam",
        "viettel",
        "vnpt",
        "mobifone",
        "vietcombank",
        "bidv",
        "vietinbank",
        "agribank",
    ]
    try:
        from pathlib import Path
        import tomllib
        rules_path = Path("config/profiles/mti/rules.toml")
        if rules_path.is_file():
            with open(rules_path, "rb") as f:
                data = tomllib.load(f)
                catalog = data.get("rules", {}).get("catalogs", {}).get("vietnam_critical_targets", [])
                if catalog:
                    return tuple(str(k).strip().lower() for k in catalog if str(k).strip())
    except Exception:
        pass
    return tuple(targets)


_VIETNAM_TARGET_KEYWORDS: tuple[str, ...] = _load_vietnam_targets()


class PublishEmergencyAlertUseCase:
    """Evaluates and immediately publishes Critical & Vietnam-targeting Flash Alerts."""

    def evaluate(
        self,
        incident_id: str,
        title: str,
        priority: str,
        facts: list[dict] | tuple | list,
        identities: list[str] | None = None,
        source_link: str | None = None,
    ) -> EmergencyAlert | None:
        """Evaluate if an incident meets emergency criteria (Critical or Vietnam target)."""
        p_lower = priority.lower()
        ident_text = " ".join(identities or []).lower()
        fact_texts = []
        is_in_the_wild = False
        has_critical_cvss = False

        for f in facts:
            val = str(f.get("value", "") if isinstance(f, dict) else getattr(f, "value", ""))
            ev_raw = f.get("evidence", []) if isinstance(f, dict) else getattr(f, "evidence", ())
            ev = " ".join(ev_raw) if isinstance(ev_raw, (list, tuple)) else str(ev_raw)
            fact_texts.append(f"{val} {ev}".lower())
            combined = f"{val} {ev}".lower()
            if "in the wild" in combined or "in-the-wild" in combined or "khai thác thực tế" in combined:
                is_in_the_wild = True
            if any(k in combined for k in ("cvss 10", "cvss 9.", "critical cvss", "rce không cần xác thực")):
                has_critical_cvss = True

        all_text = f"{title.lower()} {ident_text} {' '.join(fact_texts)}"

        # Check Condition 1: Targeting Vietnam State / Infrastructure
        is_vietnam_target = any(kw in all_text for kw in _VIETNAM_TARGET_KEYWORDS)

        # Check Condition 2: Critical Severity
        is_critical = p_lower == "critical" or is_in_the_wild or has_critical_cvss

        if not (is_vietnam_target or is_critical):
            return None

        if is_vietnam_target:
            reason = "vietnam_target"
            reason_display = "🚨 PHÁT HIỆN TẤN CÔNG NHẮM ĐẾN MỤC TIÊU VIỆT NAM"
            action_required = (
                "Kích hoạt ngay quy trình ứng phó sự cố (IRP); cách ly các kết nối đáng ngờ, "
                "rà soát IoC trên SIEM/EDR và báo cáo bộ phận SOC/An toàn thông tin."
            )
        else:
            reason = "critical_vulnerability"
            reason_display = "🔴 LỖ HỔNG BẢO MẬT MỨC ĐỘ NGUY CẤP (CRITICAL / IN-THE-WILD)"
            action_required = (
                "Kiểm tra ngay phiên bản đang sử dụng trong hệ thống; áp dụng bản vá khẩn cấp "
                "hoặc triển khai biện pháp giảm thiểu (WAF/ACL/tắt dịch vụ nếu chưa có bản vá)."
            )

        indicators_sample = "; ".join(f[:120] for f in fact_texts[:2]) if fact_texts else "Chưa có IoC cụ thể"
        targets_sample = (
            "Cơ quan / Tổ chức tại Việt Nam"
            if is_vietnam_target
            else "Hệ thống / Dịch vụ kết nối Internet"
        )

        return EmergencyAlert(
            incident_id=incident_id,
            title=title,
            priority="critical" if is_critical else priority,
            reason=reason,
            reason_display=reason_display,
            targets=targets_sample,
            indicators=indicators_sample,
            action_required=action_required,
            source_link=source_link,
            observed_at=datetime.now().isoformat(),
        )

    def render_html(self, alert: EmergencyAlert) -> str:
        """Render high-visibility Flash Alert into structured Telegram HTML with table."""
        source_html = f"\n🔗 <a href='{alert.source_link}'>Xem nguồn tin tức ban đầu</a>" if alert.source_link else ""
        p_str = alert.priority.upper()[:16]
        inc_str = alert.incident_id[:16]
        title_str = alert.title[:16]
        target_str = alert.targets[:16]
        table = (
            "<pre>\n"
            "┌──────────┬────────────────┐\n"
            "│Thuộc tính│Thông tin       │\n"
            "├──────────┼────────────────┤\n"
            f"│Mã sự cố  │{inc_str:<16}│\n"
            f"│Mức độ    │{p_str:<16}│\n"
            f"│Sự kiện   │{title_str:<16}│\n"
            f"│Mục tiêu  │{target_str:<16}│\n"
            "└──────────┴────────────────┘\n"
            "</pre>"
        )

        return (
            f"🚨 <b>[FLASH ALERT] CẢNH BÁO AN NINH NGUY CẤP</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"<b>{alert.reason_display}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{table}\n\n"
            f"🔍 <b>Tình tiết / Dấu hiệu:</b> {alert.indicators}\n\n"
            f"👉 <b>HÀNH ĐỘNG KHẨN CẤP:</b>\n"
            f"<blockquote expandable>{alert.action_required}</blockquote>\n"
            f"{source_html}\n"
        )

    async def execute(
        self,
        alert: EmergencyAlert,
        notifier: TelegramNotifierProtocol,
    ) -> bool:
        """Immediately broadcast the Flash Alert to the Telegram destination."""
        text = self.render_html(alert)
        msg_id = await notifier.send_html(text)
        logger.warning(
            "[emergency_alert] BROADCASTED FLASH ALERT for %s (reason=%s, msg_id=%s)",
            alert.incident_id,
            alert.reason,
            msg_id,
        )
        return msg_id > 0

    publish = execute


__all__ = ["PublishEmergencyAlertUseCase"]
