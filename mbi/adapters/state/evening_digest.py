"""Use Case: PublishEveningDigestUseCase.

Compiles confirmed incidents from 08:00 today to 18:00 today (10 hours day shift),
splits into 2 sorted tables (Vulnerabilities vs Campaigns/Malware) with source count,
and delivers via Telegram bot with both formatted HTML messages and a Markdown attachment.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

from mbi.application.publishing.models import DigestIncidentItem, EveningDigestReport
from mbi.application.publishing.ports import TelegramNotifierProtocol
from mbi.domain.incident_summary import derive_quick_summary, extract_incident_entities, extract_llm_summary

logger = logging.getLogger(__name__)

# UTC+7 Asia/Ho_Chi_Minh offset
LOCAL_TZ = timezone(timedelta(hours=7))

_PRIORITY_WEIGHTS: dict[str, int] = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
}

_PRIORITY_DISPLAY: dict[str, str] = {
    "critical": "CRIT",
    "high": "HIGH",
    "medium": "MED",
    "low": "LOW",
}


class PublishEveningDigestUseCase:
    """Compile and publish daily 18:00 threat intelligence digest."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)

    def compile_digest(
        self,
        start_time: datetime | str | None = None,
        end_time: datetime | str | None = None,
    ) -> EveningDigestReport:
        """Compile confirmed incidents within the daytime window (08:00 -> 18:00)."""
        now_local = datetime.now(LOCAL_TZ)

        # Default window: 08:00 today -> 18:00 today
        if start_time is None or end_time is None:
            today_8am = now_local.replace(hour=8, minute=0, second=0, microsecond=0)
            today_6pm = now_local.replace(hour=18, minute=0, second=0, microsecond=0)
            start_dt = today_8am
            end_dt = today_6pm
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

            # Fetch matched rules
            matched_rules: tuple[str, ...] = ()
            try:
                rule_rows = cur.execute(
                    "SELECT DISTINCT rule_id FROM observation_rule_decisions WHERE incident_id = ?",
                    (inc_id,),
                ).fetchall()
                matched_rules = tuple(str(r[0]) for r in rule_rows if r[0])
            except sqlite3.OperationalError:
                pass

            # Parse identities and facts
            identities_raw = json.loads(row["identity_json"]) if row["identity_json"] else []
            identities: list[str] = (
                [str(i) for i in identities_raw]
                if isinstance(identities_raw, list)
                else [f"{k}:{v}" for k, v in identities_raw.items()]
            )

            facts_raw = json.loads(row["current_facts_json"]) if row["current_facts_json"] else []
            facts: list[dict[str, Any]] = facts_raw if isinstance(facts_raw, list) else []

            # Query observation features for rich entity extraction
            obs_features: list[dict[str, Any]] = []
            try:
                feat_rows = cur.execute(
                    "SELECT features_json FROM observations WHERE incident_id = ? ORDER BY message_id DESC",
                    (inc_id,),
                ).fetchall()
                for fr in feat_rows:
                    if fr[0]:
                        try:
                            f_data = json.loads(fr[0])
                            if isinstance(f_data, dict):
                                obs_features.append(f_data)
                        except Exception:
                            pass
            except sqlite3.OperationalError:
                pass

            item = self._build_incident_item(
                inc_id=inc_id,
                first_seen=str(row["first_seen_at"] or ""),
                last_seen=str(row["last_seen_at"] or ""),
                src_count=src_count,
                source_links=source_links,
                identities=identities,
                facts=facts,
                matched_rules=matched_rules,
                features_list=obs_features,
            )

            if item.category == "vulnerability":
                vuln_items.append(item)
            else:
                camp_items.append(item)

        conn.close()

        # Sort order: Priority weight DESC, then source count DESC
        vuln_items.sort(key=lambda x: (x.priority_weight, x.source_count), reverse=True)
        camp_items.sort(key=lambda x: (x.priority_weight, x.source_count), reverse=True)

        return EveningDigestReport(
            start_time=start_dt.strftime("%H:%M %d/%m/%Y"),
            end_time=end_dt.strftime("%H:%M %d/%m/%Y"),
            vulnerabilities=tuple(vuln_items),
            campaigns=tuple(camp_items),
            total_incidents=len(vuln_items) + len(camp_items),
            total_sources=total_sources,
        )

    def _build_incident_item(  # noqa: C901
        self,
        inc_id: str,
        first_seen: str,
        last_seen: str,
        src_count: int,
        source_links: tuple[str, ...],
        identities: list[str],
        facts: list[dict[str, Any]],
        matched_rules: tuple[str, ...] = (),
        features_list: list[dict[str, Any]] | None = None,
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
            if val.upper().startswith(("CVE-", "GHSA-")):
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

        # Unified domain incident summary
        ent_actor, ent_targets, ent_cves, ent_prods, _, ent_mal = extract_incident_entities(
            facts, identity_keys=identities, features_list=features_list
        )
        all_actors = list(dict.fromkeys([*([ent_actor] if ent_actor else []), *actors]))
        all_targets = list(dict.fromkeys([*targets, *ent_targets]))
        all_cves = list(dict.fromkeys([*cves, *ent_cves]))
        all_products = list(dict.fromkeys([*products, *ent_prods]))
        all_malware = list(dict.fromkeys([*malware, *ent_mal]))

        rule_label = ", ".join(matched_rules) if matched_rules else category
        summary = derive_quick_summary(
            rule_label=rule_label,
            facts=facts,
            threat_actor=all_actors[0] if all_actors else None,
            targets=all_targets,
            cves=all_cves,
            products=all_products,
            malware=all_malware,
            llm_summary=extract_llm_summary(features_list),
        )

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
            matched_rules=matched_rules,
            first_seen_at=first_seen,
            last_seen_at=last_seen,
        )

    @staticmethod
    def _format_ascii_table(items: Sequence[DigestIncidentItem], title_col: str, max_rows: int = 8) -> str:
        if not items:
            return "  (Không ghi nhận sự cố trong khung giờ này)"
        hdr_title = "Lỗ hổng / CVE" if "lỗ" in title_col.lower() else "Mã độc / APT"
        lines = ["┌──┬───────────────┬────┬──┐"]
        lines.append(f"│ST│{hdr_title:<15}│Mức │Ng│")
        lines.append("├──┼───────────────┼────┼──┤")

        for idx, item in enumerate(items[:max_rows], 1):
            if "lỗ" in title_col.lower():
                raw_name = item.cves[0] if item.cves else (item.affected_products[0] if item.affected_products else item.title)
            else:
                raw_name = item.malware[0] if item.malware else (item.actors[0] if item.actors else item.title)

            clean_name = raw_name.replace(";", " ")
            if len(clean_name) > 15:
                clean_name = clean_name[:14] + "…"

            p_disp = _PRIORITY_DISPLAY.get(item.priority, "HIGH")
            src_str = str(item.source_count) if item.source_count < 100 else "99"

            lines.append(f"│{idx:<2}│{clean_name:<15}│{p_disp:<4}│{src_str:<2}│")

        lines.append("└──┴───────────────┴────┴──┘")
        if len(items) > max_rows:
            lines.append(f"  ... và còn {len(items) - max_rows} sự cố khác (xem chi tiết đính kèm)")
        return "\n".join(lines)

    @staticmethod
    def _format_details_list(items: Sequence[DigestIncidentItem], is_vuln: bool = True, max_chars: int = 2200) -> str:
        lines = []
        curr_len = 0
        included = 0
        for idx, it in enumerate(items, 1):
            block = [f"<b>{idx}. {it.title}</b> (<code>{it.incident_id}</code>)"]
            if is_vuln:
                cve_str = ", ".join(it.cves) if it.cves else "Chưa gắn CVE"
                prod_str = ", ".join(it.affected_products[:2]) if it.affected_products else "Chưa xác định"
                block.append(f"   • <b>CVE:</b> {cve_str} | <b>Sản phẩm:</b> {prod_str}")
            else:
                act_str = ", ".join(it.actors) if it.actors else "Chưa rõ nhóm"
                block.append(f"   • <b>Tác nhân:</b> {act_str}")
            if it.matched_rules:
                block.append(f"   • <b>Rules matched:</b> {', '.join(it.matched_rules)}")
            block.append(f"   • <b>Tóm tắt:</b> {it.summary}")
            block.append("")
            block_text = "\n".join(block)
            if curr_len + len(block_text) > max_chars:
                break
            lines.append(block_text)
            curr_len += len(block_text)
            included += 1

        if included < len(items):
            remain = len(items) - included
            lines.append(f"<i>... và {remain} sự cố khác trong file đính kèm.</i>")

        return "\n".join(lines)

    def render_telegram_html(self, report: EveningDigestReport) -> list[str]:
        """Render concise, aesthetic HTML chunks for Telegram."""
        header = (
            f"🌆 <b>BÁO CÁO TỔNG KẾT AN NINH MẠNG CUỐI NGÀY (18:00)</b>\n"
            f"📅 <i>Khung thời gian tổng hợp: {report.start_time} ➔ {report.end_time}</i>\n\n"
            f"• <b>Tổng số sự cố ghi nhận trong ngày:</b> {report.total_incidents}\n"
            f"• <b>Tổng số nguồn tin độc lập:</b> {report.total_sources}\n\n"
        )

        t1 = self._format_ascii_table(report.vulnerabilities, "Lỗ hổng / CVE")
        d1 = self._format_details_list(report.vulnerabilities, is_vuln=True, max_chars=2200)
        sec1 = (
            f"🛡 <b>BẢNG 1: DANH SÁCH LỖ HỔNG BẢO MẬT ({len(report.vulnerabilities)})</b>\n"
            f"<pre>\n{t1}\n</pre>\n\n"
        )
        if report.vulnerabilities:
            sec1 += f"<blockquote expandable>\n<b>Chi tiết lỗ hổng hàng đầu:</b>\n\n{d1}</blockquote>\n\n"

        t2 = self._format_ascii_table(report.campaigns, "Mã độc / Tác nhân")
        d2 = self._format_details_list(report.campaigns, is_vuln=False, max_chars=2200)
        sec2 = (
            f"👾 <b>BẢNG 2: MÃ ĐỘC & CHIẾN DỊCH TẤN CÔNG ({len(report.campaigns)})</b>\n"
            f"<pre>\n{t2}\n</pre>\n\n"
        )
        if report.campaigns:
            sec2 += f"<blockquote expandable>\n<b>Chi tiết mã độc & chiến dịch:</b>\n\n{d2}</blockquote>\n\n"

        footer = "📁 <i>Báo cáo Markdown chi tiết đính kèm bên dưới.</i>"

        full_content = header + sec1 + sec2 + footer
        if len(full_content) <= 3800:
            return [full_content]

        chunk1 = header + sec1
        chunk2 = sec2 + footer
        return [chunk1, chunk2]

    def render_markdown_document(self, report: EveningDigestReport) -> str:
        """Render complete Markdown document with structured tables for attachment."""
        lines: list[str] = [
            "# Báo Cáo Tổng Kết An Ninh Mạng Cuối Ngày (18:00)",
            "",
            f"- **Khung thời gian tổng hợp:** {report.start_time} ➔ {report.end_time}",
            f"- **Tổng số sự cố đã xác nhận:** {report.total_incidents}",
            f"- **Tổng số tin nguồn độc lập:** {report.total_sources}",
            f"- **Thời điểm khởi tạo báo cáo:** {report.generated_at}",
            "",
            "---",
            "",
            f"## BẢNG 1: DANH SÁCH LỖ HỔNG BẢO MẬT & ADVISORY ({len(report.vulnerabilities)})",
            "",
            "| STT | Mã Sự Cố | Lỗ hổng / CVE | Sản phẩm ảnh hưởng | Mức độ | Số tin nguồn | Tóm tắt & Trạng thái |",
            "| :---: | :---: | :--- | :--- | :---: | :---: | :--- |",
        ]

        for idx, item in enumerate(report.vulnerabilities, 1):
            cve_str = ", ".join(item.cves) if item.cves else "N/A"
            prods = ", ".join(item.affected_products[:2]) if item.affected_products else "N/A"
            lines.append(
                f"| {idx} | `{item.incident_id}` | **{cve_str}** | {prods} | **{item.priority.upper()}** | 📰 **{item.source_count}** | {item.summary} |"
            )

        lines.extend([
            "",
            "---",
            "",
            f"## BẢNG 2: MÃ ĐỘC, BOTNET & CHIẾN DỊCH TẤN CÔNG APT ({len(report.campaigns)})",
            "",
            "| STT | Mã Sự Cố | Mã độc / Chiến dịch | Tác nhân (APT) | Mục tiêu nhắm đến | Mức độ | Số tin nguồn | Hành vi & Kỹ thuật |",
            "| :---: | :---: | :--- | :--- | :--- | :---: | :---: | :--- |",
        ])

        for idx, item in enumerate(report.campaigns, 1):
            mal_str = ", ".join(item.malware) if item.malware else item.title
            act_str = ", ".join(item.actors) if item.actors else "Unknown"
            tar_str = ", ".join(item.targets[:2]) if item.targets else "Internet-exposed devices"
            lines.append(
                f"| {idx} | `{item.incident_id}` | **{mal_str}** | {act_str} | {tar_str} | **{item.priority.upper()}** | 📰 **{item.source_count}** | {item.summary} |"
            )

        return "\n".join(lines)

    async def execute(
        self,
        notifier: TelegramNotifierProtocol,
        start_time: datetime | str | None = None,
        end_time: datetime | str | None = None,
        send_document: bool = True,
    ) -> EveningDigestReport:
        """Compile digest, send HTML chunks to Telegram, and optionally attach full Markdown file."""
        report = self.compile_digest(start_time, end_time)
        chunks = self.render_telegram_html(report)

        from mbi.adapters.state.alert_tracker import record_sent_telegram_message

        chat_id = str(getattr(notifier, "destination_chat", "") or "")
        total_chunks = len(chunks)
        for idx, chunk in enumerate(chunks, 1):
            msg_id = await notifier.send_html(chunk)
            if msg_id and msg_id > 0:
                suffix = f" [Phần {idx}/{total_chunks}]" if total_chunks > 1 else ""
                record_sent_telegram_message(
                    self._db_path,
                    telegram_message_id=int(msg_id),
                    message_kind="evening_digest",
                    chat_id=chat_id,
                    title=f"Bản tin tối ({report.start_time} - {report.end_time}){suffix}",
                    content_html=chunk,
                )

        if send_document and report.total_incidents > 0:
            md_content = self.render_markdown_document(report)
            filename = f"mti_evening_digest_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
            caption = f"MTI Evening Threat Digest ({report.start_time} - {report.end_time})"
            doc_msg_id = await notifier.send_document(
                filename=filename,
                content=md_content.encode("utf-8"),
                caption=caption,
            )
            if doc_msg_id and doc_msg_id > 0:
                record_sent_telegram_message(
                    self._db_path,
                    telegram_message_id=int(doc_msg_id),
                    message_kind="evening_digest_doc",
                    chat_id=chat_id,
                    title=caption,
                    attachment_filename=filename,
                    attachment_content=md_content,
                )

        return report
