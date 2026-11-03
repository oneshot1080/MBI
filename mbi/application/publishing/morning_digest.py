"""Use Case 1: PublishMorningDigestUseCase.

Compiles confirmed incidents from 18:00 yesterday to 08:00 today (14 hours),
splits into 2 sorted tables (Vulnerabilities vs Campaigns/Malware) with source count,
and delivers via Telegram bot with both formatted HTML messages and a Markdown attachment.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import DigestIncidentItem, MorningDigestReport
from .ports import TelegramNotifierProtocol

logger = logging.getLogger(__name__)

# UTC+7 Asia/Ho_Chi_Minh offset
LOCAL_TZ = timezone(timedelta(hours=7))

_PRIORITY_WEIGHTS: dict[str, int] = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
}

_PRIORITY_EMOJIS: dict[str, int] = {
    "critical": "🔴",
    "high": "🟠",
    "medium": "🟡",
    "low": "🔵",
}


class PublishMorningDigestUseCase:
    """Compiles and publishes the daily 08:00 AM threat intelligence digest."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)

    def compile_digest(
        self,
        start_time: datetime | str | None = None,
        end_time: datetime | str | None = None,
    ) -> MorningDigestReport:
        """Compile confirmed incidents within the time window."""
        now_local = datetime.now(LOCAL_TZ)

        # Default window: 18:00 yesterday -> 08:00 today
        if start_time is None or end_time is None:
            today_8am = now_local.replace(hour=8, minute=0, second=0, microsecond=0)
            yesterday_6pm = (today_8am - timedelta(days=1)).replace(hour=18, minute=0, second=0, microsecond=0)
            start_dt = yesterday_6pm
            end_dt = today_8am
        else:
            start_dt = (
                datetime.fromisoformat(str(start_time))
                if isinstance(start_time, str)
                else start_time
            )
            end_dt = (
                datetime.fromisoformat(str(end_time))
                if isinstance(end_time, str)
                else end_time
            )

        start_iso = start_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        end_iso = end_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        query = """
        SELECT 
            i.incident_id, i.first_seen_at, i.last_seen_at, i.identity_json, i.current_facts_json,
            (SELECT COUNT(*) FROM incident_sources s WHERE s.incident_id = i.incident_id) as src_count
        FROM incidents i
        WHERE (i.first_seen_at >= ? AND i.first_seen_at <= ?)
           OR (i.last_seen_at >= ? AND i.last_seen_at <= ?)
        """
        rows = cur.execute(query, (start_iso, end_iso, start_iso, end_iso)).fetchall()

        vuln_items: list[DigestIncidentItem] = []
        camp_items: list[DigestIncidentItem] = []
        total_sources = 0

        for row in rows:
            inc_id = str(row["incident_id"])
            src_count = int(row["src_count"] or 1)
            total_sources += src_count

            # Fetch source links
            src_links_rows = cur.execute(
                "SELECT canonical_url FROM incident_sources WHERE incident_id = ?",
                (inc_id,),
            ).fetchall()
            source_links = tuple(
                str(r["canonical_url"]) for r in src_links_rows if r["canonical_url"]
            )

            # Parse identities and facts
            identities_raw = json.loads(row["identity_json"]) if row["identity_json"] else []
            identities: list[str] = (
                [str(i) for i in identities_raw]
                if isinstance(identities_raw, list)
                else [f"{k}:{v}" for k, v in identities_raw.items()]
            )

            facts_raw = json.loads(row["current_facts_json"]) if row["current_facts_json"] else []
            facts: list[dict] = facts_raw if isinstance(facts_raw, list) else []

            item = self._build_incident_item(
                inc_id=inc_id,
                first_seen=str(row["first_seen_at"] or ""),
                last_seen=str(row["last_seen_at"] or ""),
                src_count=src_count,
                source_links=source_links,
                identities=identities,
                facts=facts,
            )

            if item.category == "vulnerability":
                vuln_items.append(item)
            else:
                camp_items.append(item)

        # Composite sort: Priority weight DESC -> Source count DESC -> First seen DESC
        vuln_items.sort(
            key=lambda x: (x.priority_weight, x.source_count, x.first_seen_at),
            reverse=True,
        )
        camp_items.sort(
            key=lambda x: (x.priority_weight, x.source_count, x.first_seen_at),
            reverse=True,
        )

        conn.close()

        return MorningDigestReport(
            start_time=start_dt.strftime("%H:%M %d/%m/%Y"),
            end_time=end_dt.strftime("%H:%M %d/%m/%Y"),
            vulnerabilities=tuple(vuln_items),
            campaigns=tuple(camp_items),
            total_incidents=len(vuln_items) + len(camp_items),
            total_sources=total_sources,
        )

    def _build_incident_item(
        self,
        inc_id: str,
        first_seen: str,
        last_seen: str,
        src_count: int,
        source_links: tuple[str, ...],
        identities: list[str],
        facts: list[dict],
    ) -> DigestIncidentItem:
        """Parse structured fields and determine category, priority, and summary."""
        cves: list[str] = []
        products: list[str] = []
        actors: list[str] = []
        malware: list[str] = []
        targets: list[str] = []
        fact_texts: list[str] = []
        is_in_the_wild = False
        priority = "high"

        for ident in identities:
            val = ident.split(":", 1)[-1].strip() if ":" in ident else ident.strip()
            val_lower = val.lower()
            if val.upper().startswith("CVE-"):
                cves.append(val.upper())
            elif any(
                k in val_lower
                for k in ("rat", "webshell", "trojan", "stealer", "backdoor", "loader", "botnet")
            ):
                malware.append(val)
            elif any(k in val_lower for k in ("apt", "group", "typhoon", "sleet", "storm", "chollima")):
                actors.append(val)
            elif ";" in val or any(
                p in val_lower for p in ("microsoft", "linux", "apple", "oracle", "apache", "dell", "synology")
            ):
                products.append(val)

        for fact in facts:
            f_type = str(fact.get("type", "")).lower()
            f_val = str(fact.get("value", ""))
            f_ev = " ".join(fact.get("evidence", [])) if isinstance(fact.get("evidence"), list) else ""
            combined = f"{f_val} {f_ev}".lower()

            if "exploited in the wild" in combined or "in-the-wild" in combined:
                is_in_the_wild = True

            if f_type in ("affected_product", "affected_vendor") or "product" in f_type:
                if f_val and f_val not in products:
                    products.append(f_val)
            elif f_type in ("campaign_target", "victim", "target") or "target" in f_type:
                if f_val and f_val not in targets:
                    targets.append(f_val)
            elif f_type in ("malware_deployment", "malware", "botnet"):
                if f_val and f_val not in malware:
                    malware.append(f_val)
            elif f_type in ("threat_actor", "actor", "botnet_operator"):
                if f_val and f_val not in actors:
                    actors.append(f_val)

            if f_val:
                fact_texts.append(f_val)

        # Decide category:
        # If it has explicit malware, actor, botnet, or ransomware indicators -> "campaign"
        # Otherwise if it has CVEs, vendor advisories, or product vulnerabilities -> "vulnerability"
        if malware or actors or any(k in " ".join(fact_texts).lower() for k in ("botnet", "ransomware", "apt ", "espionage")):
            category = "campaign"
        else:
            category = "vulnerability"

        # Determine priority:
        if is_in_the_wild or any("cvss 10" in t.lower() or "cvss 9." in t.lower() or "0-day" in t.lower() for t in fact_texts):
            priority = "critical"
        elif any("critical" in t.lower() for t in fact_texts):
            priority = "critical"
        else:
            priority = "high"

        # Generate readable title
        if cves:
            primary_cve = cves[0]
            prod_str = products[0].replace(";", " ") if products else ""
            title = f"{primary_cve} - {prod_str}".strip(" -")
        elif malware:
            actor_str = f"({actors[0]})" if actors else ""
            title = f"Mã độc {malware[0]} {actor_str}".strip()
        elif actors:
            title = f"Chiến dịch APT {actors[0]}"
        elif products:
            title = f"Lỗ hổng bảo mật {products[0].replace(';', ' ')}"
        else:
            title = f"Sự cố an ninh {inc_id}"

        summary = "; ".join(fact_texts[:2]) if fact_texts else "Chưa có mô tả chi tiết."

        return DigestIncidentItem(
            incident_id=inc_id,
            title=title,
            category=category,
            priority=priority,
            priority_weight=_PRIORITY_WEIGHTS.get(priority, 1),
            source_count=src_count,
            cves=tuple(cves),
            affected_products=tuple(products),
            actors=tuple(actors),
            malware=tuple(malware),
            targets=tuple(targets),
            summary=summary,
            source_links=source_links,
            first_seen_at=first_seen,
            last_seen_at=last_seen,
        )

    def render_telegram_html(self, report: MorningDigestReport) -> list[str]:
        """Format the report into clean Telegram HTML chunks (capped <= 3800 chars)."""
        chunks: list[str] = []
        header = (
            f"🌅 <b>BÁO CÁO TÌNH BÁO AN NINH MẠNG BUỔI SÁNG (08:00)</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"⏱ <b>Khung tổng hợp:</b> {report.start_time} ➔ {report.end_time}\n"
            f"📊 <b>Tổng quan:</b> <b>{report.total_incidents} sự cố đã xác nhận</b> "
            f"({len(report.vulnerabilities)} lỗ hổng, {len(report.campaigns)} chiến dịch/mã độc)\n"
            f"📰 <b>Dữ liệu thu thập:</b> {report.total_sources} tin nguồn độc lập\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        )

        current_chunk = header

        # --- SECTION 1: LỖ HỔNG BẢO MẬT ---
        sec1_title = f"🛡 <b>BẢNG 1: DANH SÁCH LỖ HỔNG BẢO MẬT ({len(report.vulnerabilities)})</b>\n\n"
        if len(current_chunk) + len(sec1_title) > 3800:
            chunks.append(current_chunk)
            current_chunk = sec1_title
        else:
            current_chunk += sec1_title

        for idx, item in enumerate(report.vulnerabilities, 1):
            emoji = _PRIORITY_EMOJIS.get(item.priority, "⚪")
            src_str = f"<b>{item.source_count} tin nguồn</b>"
            prods = ", ".join(item.affected_products[:2]) if item.affected_products else "Chưa xác định"
            cve_str = ", ".join(item.cves) if item.cves else "Chưa gắn CVE"

            entry = (
                f"{idx}. {emoji} <b>[{item.priority.upper()}] {item.title}</b> (<code>{item.incident_id}</code>)\n"
                f"   • <b>Mã CVE:</b> {cve_str}\n"
                f"   • <b>Sản phẩm:</b> {prods}\n"
                f"   • <b>Số tin nguồn:</b> 📰 {src_str}\n"
                f"   • <b>Tóm tắt:</b> {item.summary[:180]}\n\n"
            )

            if len(current_chunk) + len(entry) > 3800:
                chunks.append(current_chunk)
                current_chunk = entry
            else:
                current_chunk += entry

        # --- SECTION 2: MÃ ĐỘC & CHIẾN DỊCH TẤN CÔNG ---
        sec2_title = f"\n👾 <b>BẢNG 2: MÃ ĐỘC & CHIẾN DỊCH TẤN CÔNG ({len(report.campaigns)})</b>\n\n"
        if len(current_chunk) + len(sec2_title) > 3800:
            chunks.append(current_chunk)
            current_chunk = sec2_title
        else:
            current_chunk += sec2_title

        for idx, item in enumerate(report.campaigns, 1):
            emoji = _PRIORITY_EMOJIS.get(item.priority, "⚪")
            src_str = f"<b>{item.source_count} tin nguồn</b>"
            actors_str = ", ".join(item.actors) if item.actors else "Chưa rõ nhóm"
            targets_str = ", ".join(item.targets[:2]) if item.targets else "Hệ thống kết nối Internet"

            entry = (
                f"{idx}. {emoji} <b>[{item.priority.upper()}] {item.title}</b> (<code>{item.incident_id}</code>)\n"
                f"   • <b>Tác nhân / APT:</b> {actors_str}\n"
                f"   • <b>Mục tiêu nhắm đến:</b> {targets_str}\n"
                f"   • <b>Số tin nguồn:</b> 📰 {src_str}\n"
                f"   • <b>Hành vi / Tác động:</b> {item.summary[:180]}\n\n"
            )

            if len(current_chunk) + len(entry) > 3800:
                chunks.append(current_chunk)
                current_chunk = entry
            else:
                current_chunk += entry

        if current_chunk.strip():
            chunks.append(current_chunk)

        return chunks

    def render_markdown_document(self, report: MorningDigestReport) -> str:
        """Render complete Markdown document with structured tables for attachment."""
        lines: list[str] = [
            f"# Báo Cáo Tình Báo An Ninh Mạng Buổi Sáng (08:00)",
            f"",
            f"- **Khung thời gian tổng hợp:** {report.start_time} ➔ {report.end_time}",
            f"- **Tổng số sự cố đã xác nhận:** {report.total_incidents}",
            f"- **Tổng số tin nguồn độc lập:** {report.total_sources}",
            f"- **Thời điểm khởi tạo báo cáo:** {report.generated_at}",
            f"",
            f"---",
            f"",
            f"## BẢNG 1: DANH SÁCH LỖ HỔNG BẢO MẬT & ADVISORY ({len(report.vulnerabilities)})",
            f"",
            f"| STT | Mã Sự Cố | Lỗ hổng / CVE | Sản phẩm ảnh hưởng | Mức độ | Số tin nguồn | Tóm tắt & Trạng thái |",
            f"| :---: | :---: | :--- | :--- | :---: | :---: | :--- |",
        ]

        for idx, item in enumerate(report.vulnerabilities, 1):
            cve_str = ", ".join(item.cves) if item.cves else "N/A"
            prods = ", ".join(item.affected_products[:2]) if item.affected_products else "N/A"
            lines.append(
                f"| {idx} | `{item.incident_id}` | **{cve_str}** | {prods} | **{item.priority.upper()}** | 📰 **{item.source_count}** | {item.summary[:120]} |"
            )

        lines.extend([
            f"",
            f"---",
            f"",
            f"## BẢNG 2: MÃ ĐỘC, BOTNET & CHIẾN DỊCH TẤN CÔNG APT ({len(report.campaigns)})",
            f"",
            f"| STT | Mã Sự Cố | Mã độc / Chiến dịch | Tác nhân (APT) | Mục tiêu nhắm đến | Mức độ | Số tin nguồn | Hành vi & Kỹ thuật |",
            f"| :---: | :---: | :--- | :--- | :--- | :---: | :---: | :--- |",
        ])

        for idx, item in enumerate(report.campaigns, 1):
            mal_str = ", ".join(item.malware) if item.malware else item.title
            act_str = ", ".join(item.actors) if item.actors else "Unknown"
            tar_str = ", ".join(item.targets[:2]) if item.targets else "Internet-exposed devices"
            lines.append(
                f"| {idx} | `{item.incident_id}` | **{mal_str}** | {act_str} | {tar_str} | **{item.priority.upper()}** | 📰 **{item.source_count}** | {item.summary[:120]} |"
            )

        return "\n".join(lines)

    async def execute(
        self,
        notifier: TelegramNotifierProtocol,
        start_time: datetime | str | None = None,
        end_time: datetime | str | None = None,
        send_document: bool = True,
    ) -> MorningDigestReport:
        """Compile digest, send HTML chunks to Telegram, and optionally attach full Markdown file."""
        report = self.compile_digest(start_time, end_time)
        chunks = self.render_telegram_html(report)

        for chunk in chunks:
            await notifier.send_html(chunk)

        if send_document and report.total_incidents > 0:
            md_content = self.render_markdown_document(report)
            filename = f"mti_morning_digest_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
            caption = f"MTI Morning Threat Digest ({report.start_time} - {report.end_time})"
            await notifier.send_document(
                filename=filename,
                content=md_content.encode("utf-8"),
                caption=caption,
            )

        logger.info(
            "[morning_digest] Published morning digest (%d incidents, %d sources, %d chunks)",
            report.total_incidents,
            report.total_sources,
            len(chunks),
        )
        return report


__all__ = ["PublishMorningDigestUseCase"]
