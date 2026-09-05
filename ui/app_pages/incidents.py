"""Incidents page: audit-safe incident query with telemetry and direct source references."""

from __future__ import annotations

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.docs import doc_help
from ui._lib.incident_feed import get_source_and_vendor_status, load_incident_cards
from ui._lib.output import render_result
from ui._lib.profiles_manager import load_profiles, resolve_profile_config_path

_CONFIG_PATH = "config/production.toml"

st.header("Incidents")
st.caption(
    "Audit-safe incident status query across registered components.",
    help=doc_help("incidents.status"),
)

# 0. Profile Selector
profiles = load_profiles()
profile_map = {p.id: p for p in profiles}
profile_keys = list(profile_map.keys())
selected_profile_id = st.radio(
    "Chọn Channel Profile:",
    options=profile_keys,
    format_func=lambda pid: f"{profile_map[pid].name} ({pid.upper()})"
    if pid in profile_map
    else pid,
    horizontal=True,
    key="incidents_profile_selector",
)
selected_profile = profile_map.get(selected_profile_id)
is_sni = selected_profile_id == "sni"
current_config_path = (
    resolve_profile_config_path(selected_profile) if selected_profile else _CONFIG_PATH
)

# 1. Telemetry summary: Info Source & Vendor status for selected profile
telemetry = get_source_and_vendor_status(profile_id=selected_profile_id)
st.text(
    f"Source: {telemetry['source_type'].capitalize()} ({telemetry['source_channel']}) "
    f"| Checkpoint: #{telemetry['source_checkpoint']} "
    f"| AI vendor: {telemetry['analyzer_vendor']} ({telemetry['analyzer_model']}) "
    f"| Total incidents: {telemetry['total_incidents']}"
)

c1, c2 = st.columns(2)
with c1:
    st.text(f"Kênh nguồn: {telemetry['source_type'].upper()} ({telemetry['source_channel']})")
    st.text(
        f"Checkpoint: #{telemetry['source_checkpoint']} (Cập nhật: {telemetry.get('source_checkpoint_time', 'N/A')})"
    )
with c2:
    st.text(f"Tổng số sự việc: {telemetry['total_incidents']}")
    st.text(f"Tổng số quan sát: {telemetry.get('total_observations', 0)}")

st.divider()

# 2. CLI action button (preserved for test contract compatibility)
if st.button(
    "Load incident status",
    icon=":material/refresh:",
    key="incident_status",
    help=doc_help("incidents.status"),
):
    with st.spinner("Loading incident status..."):
        render_result(
            run_cli(["incident-status", "--config", str(current_config_path), "--limit", "50"])
        )

# 3. Incident feed and direct source visualizer
st.subheader("Incident Feed")
cards = load_incident_cards(
    source_channel=telemetry.get("source_channel"), profile_id=selected_profile_id
)

if not cards:
    st.info("No incidents recorded in the operational database.")
else:
    sev_emojis = {
        "CRITICAL": "🔴",
        "HIGH": "🟠",
        "MEDIUM": "🟡",
        "LOW": "🔵",
    }

    crit_cnt = sum(1 for c in cards if c.severity == "CRITICAL")
    high_cnt = sum(1 for c in cards if c.severity == "HIGH")
    med_cnt = sum(1 for c in cards if c.severity == "MEDIUM")
    low_cnt = len(cards) - crit_cnt - high_cnt - med_cnt

    ms1, ms2, ms3, ms4 = st.columns(4)
    ms1.metric("🔴 Critical", crit_cnt)
    ms2.metric("🟠 High", high_cnt)
    ms3.metric("🟡 Medium", med_cnt)
    ms4.metric("🔵 Low / Khác", low_cnt)

    table_data = []
    for c in cards:
        time_str = c.last_seen_at[:16].replace("T", " ")
        sev_label = f"{sev_emojis.get(c.severity, '⚪')} {c.severity}"
        if is_sni:
            table_data.append(
                {
                    "Thời gian": time_str,
                    "Mức độ": sev_label,
                    "Tóm tắt sự việc": c.summary or "-",
                    "Dịch vụ MB": ", ".join(c.affected_products[:3])
                    if c.affected_products
                    else "-",
                    "Loại sự cố": c.event_type,
                }
            )
        else:
            table_data.append(
                {
                    "Thời gian": time_str,
                    "Mức độ": sev_label,
                    "Tóm tắt sự việc": c.summary or "-",
                    "Loại sự việc": c.event_type,
                    "Thủ phạm": c.threat_actor or "-",
                    "CVE": ", ".join(c.cves) if c.cves else "-",
                    "Sản phẩm": ", ".join(c.affected_products[:3]) if c.affected_products else "-",
                }
            )

    st.dataframe(
        table_data,
        column_config={
            "Thời gian": st.column_config.TextColumn("Thời gian", width="small"),
            "Mức độ": st.column_config.TextColumn("Mức độ", width="small"),
            "Tóm tắt sự việc": st.column_config.TextColumn(
                "Tóm tắt sự việc",
                help="Tóm tắt nhanh diễn biến sự việc",
                width="large",
            ),
            "Loại sự việc": st.column_config.TextColumn("Loại sự việc", width="small"),
            "Thủ phạm": st.column_config.TextColumn("Thủ phạm", width="small"),
            "CVE": st.column_config.TextColumn("CVE", width="small"),
            "Sản phẩm": st.column_config.TextColumn("Sản phẩm", width="medium"),
            "Dịch vụ MB": st.column_config.TextColumn("Dịch vụ MB", width="medium"),
            "Loại sự cố": st.column_config.TextColumn("Loại sự cố", width="small"),
        },
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("Chi tiết sự việc & Đối chiếu nguồn")
    for card in cards[:20]:
        emoji = sev_emojis.get(card.severity, "⚪")
        summary_title = card.summary or card.event_type
        if len(summary_title) > 90:
            summary_title = summary_title[:87] + "..."
        detail_header = f"{emoji} [{card.severity}] {summary_title}"
        if is_sni and card.affected_products:
            detail_header += f" ({', '.join(card.affected_products[:2])})"

        with st.expander(detail_header):
            if card.summary:
                st.info(f"**Tóm tắt sự việc:** {card.summary}", icon="ℹ️")

            col_meta1, col_meta2 = st.columns(2)
            with col_meta1:
                st.markdown(f"**Mã sự việc:** `{card.incident_id}`")
                event_type_label = "Loại sự cố" if is_sni else "Loại sự việc"
                st.markdown(f"**{event_type_label}:** {card.event_type}")
                st.markdown(f"**Thời gian phát hiện:** {card.first_seen_at[:19].replace('T', ' ')}")
                st.markdown(f"**Cập nhật lần cuối:** {card.last_seen_at[:19].replace('T', ' ')}")
                st.markdown(f"**Quan sát / Hiệu chỉnh:** {card.observation_count} / {card.revision_count}")
            with col_meta2:
                if is_sni:
                    if card.affected_products:
                        st.markdown(f"**Dịch vụ MB:** {', '.join(card.affected_products)}")
                    if card.targets:
                        st.markdown(f"**Hiện tượng / Mã lỗi:** {', '.join(card.targets)}")
                else:
                    if card.threat_actor:
                        st.markdown(f"**Thủ phạm:** {card.threat_actor}")
                    if card.cves:
                        st.markdown(f"**Mã CVE:** `{', '.join(card.cves)}`")
                    if card.affected_products:
                        st.markdown(f"**Sản phẩm:** {', '.join(card.affected_products)}")
                    if card.targets:
                        st.markdown(f"**Mục tiêu:** {', '.join(card.targets)}")

            if card.source_url:
                st.markdown(f"🔗 **Link tin nhắn gốc:** [{card.source_url}]({card.source_url})")
            elif card.source_message_id:
                st.markdown(f"**Source Message ID:** `#{card.source_message_id}`")
