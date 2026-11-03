"""Use Case 2: PublishEventDeltaAlertUseCase.

Detects and notifies substantive progress updates on confirmed incidents:
- New vendor patch release / security advisory
- New attack vector / public PoC / in-the-wild exploitation
- Expanded scope (new affected products, platforms, or targets)
"""

from __future__ import annotations

import logging
from datetime import datetime

from .models import IncidentDelta
from .ports import TelegramNotifierProtocol

logger = logging.getLogger(__name__)

_PRIORITY_EMOJIS: dict[str, str] = {
    "critical": "🔴",
    "high": "🟠",
    "medium": "🟡",
    "low": "🔵",
}


class PublishEventDeltaAlertUseCase:
    """Evaluates and publishes real-time progress updates for confirmed incidents."""

    def detect_deltas(
        self,
        incident_id: str,
        title: str,
        priority: str,
        previous_facts: list[dict] | tuple | list,
        new_facts: list[dict] | tuple | list,
        source_link: str | None = None,
    ) -> list[IncidentDelta]:
        """Compare previous vs new facts to detect substantive updates."""
        deltas: list[IncidentDelta] = []
        prev_values = {
            str(f.get("value", "") if isinstance(f, dict) else getattr(f, "value", "")).strip().lower()
            for f in previous_facts
        }
        prev_types = {
            str(f.get("type", "") if isinstance(f, dict) else getattr(f, "type", "")).strip().lower()
            for f in previous_facts
        }

        for nf in new_facts:
            f_type = str(nf.get("type", "") if isinstance(nf, dict) else getattr(nf, "type", "")).strip().lower()
            f_val = str(nf.get("value", "") if isinstance(nf, dict) else getattr(nf, "value", "")).strip()
            ev_raw = nf.get("evidence", []) if isinstance(nf, dict) else getattr(nf, "evidence", ())
            f_ev = " ".join(ev_raw) if isinstance(ev_raw, (list, tuple)) else str(ev_raw)
            combined = f"{f_val} {f_ev}".lower()

            if not f_val or f_val.lower() in prev_values:
                continue

            # 1. New Vendor Patch or Advisory
            if (
                f_type in ("patch", "advisory", "security_alert")
                or "bản vá" in combined
                or "patch" in combined
                or "fixed in" in combined
                or "security alert" in combined
            ):
                deltas.append(
                    IncidentDelta(
                        incident_id=incident_id,
                        title=title,
                        priority=priority,
                        update_type="patch",
                        headline="🛡️ CẬP NHẬT BẢN VÁ TỪ NHÀ CUNG CẤP",
                        details=(f_val, *([f_ev] if f_ev else [])),
                        source_link=source_link,
                        observed_at=datetime.now().isoformat(),
                    )
                )

            # 2. New Attack Vector / In-The-Wild / Public PoC
            elif (
                f_type == "exploitation_status"
                or "in the wild" in combined
                or "in-the-wild" in combined
                or "poc" in combined
                or "khai thác thực tế" in combined
            ):
                deltas.append(
                    IncidentDelta(
                        incident_id=incident_id,
                        title=title,
                        priority=priority,
                        update_type="attack_vector",
                        headline="⚠️ CẬP NHẬT NGUY CƠ / VECTOR KHAI THÁC MỚI",
                        details=(f_val, *([f_ev] if f_ev else [])),
                        source_link=source_link,
                        observed_at=datetime.now().isoformat(),
                    )
                )

            # 3. Expanded Scope / New Affected Products
            elif f_type in ("affected_product", "affected_vendor") and f_val.lower() not in prev_values:
                deltas.append(
                    IncidentDelta(
                        incident_id=incident_id,
                        title=title,
                        priority=priority,
                        update_type="scope",
                        headline="📦 MỞ RỘNG PHẠM VI ẢNH HƯỞNG / SẢN PHẨM MỚI",
                        details=(f"Sản phẩm mới xác nhận ảnh hưởng: {f_val}",),
                        source_link=source_link,
                        observed_at=datetime.now().isoformat(),
                    )
                )

        return deltas

    def render_html(self, delta: IncidentDelta) -> str:
        """Render a single delta update into structured Telegram HTML with table."""
        bullets = "\n".join(f"• {d}" for d in delta.details)
        source_html = f"\n🔗 <a href='{delta.source_link}'>Xem nguồn tin tức</a>" if delta.source_link else ""
        p_str = delta.priority.upper()[:10]
        title_str = delta.title[:24]
        type_str = delta.update_type.upper()[:24]
        table = (
            "┌───────────────┬────────────────────────────┐\n"
            "│ THUỘC TÍNH    │ THÔNG TIN CẬP NHẬT         │\n"
            "├───────────────┼────────────────────────────┤\n"
            f"│ Mã sự cố      │ {delta.incident_id:<26} │\n"
            f"│ Mức độ        │ {p_str:<26} │\n"
            f"│ Sự kiện       │ {title_str:<26} │\n"
            f"│ Phân loại     │ {type_str:<26} │\n"
            "└───────────────┴────────────────────────────┘"
        )

        return (
            f"🔄 <b>CẬP NHẬT TIẾN TRÌNH SỰ CỐ</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"<b>{delta.headline}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"<pre>\n{table}\n</pre>\n"
            f"📌 <b>NỘI DUNG CHI TIẾT:</b>\n"
            f"<blockquote expandable>{bullets}</blockquote>\n"
            f"{source_html}\n"
        )

    async def execute(
        self,
        delta: IncidentDelta,
        notifier: TelegramNotifierProtocol,
    ) -> bool:
        """Publish the delta update immediately via Telegram."""
        text = self.render_html(delta)
        msg_id = await notifier.send_html(text)
        logger.info(
            "[event_delta] Published delta alert for %s (type=%s, msg_id=%s)",
            delta.incident_id,
            delta.update_type,
            msg_id,
        )
        return msg_id > 0

    publish = execute


__all__ = ["PublishEventDeltaAlertUseCase"]
