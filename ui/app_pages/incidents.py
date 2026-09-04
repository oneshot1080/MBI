"""Incidents page: audit-safe incident query with telemetry and direct source references."""

from __future__ import annotations

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.docs import doc_help
from ui._lib.incident_feed import get_source_and_vendor_status, load_incident_cards
from ui._lib.output import render_result

_CONFIG_PATH = "config/production.toml"

st.header("Incidents")
st.caption(
    "Audit-safe incident status query across registered components.",
    help=doc_help("incidents.status"),
)

# 1. Telemetry summary: Info Source & Vendor status
telemetry = get_source_and_vendor_status()
st.text(
    f"Source: {telemetry['source_type'].capitalize()} ({telemetry['source_channel']}) "
    f"| Checkpoint: #{telemetry['source_checkpoint']} "
    f"| AI vendor: {telemetry['analyzer_vendor']} ({telemetry['analyzer_model']}) "
    f"| Total incidents: {telemetry['total_incidents']}"
)

st.divider()

# 2. CLI action button (preserved for test contract compatibility)
if st.button(
    "Load incident status",
    icon=":material/refresh:",
    key="incident_status",
    help=doc_help("incidents.status"),
):
    with st.spinner("Loading incident status..."):
        render_result(run_cli(["incident-status", "--config", _CONFIG_PATH, "--limit", "50"]))

# 3. Incident feed and direct source visualizer
st.subheader("Incident Feed")
cards = load_incident_cards(source_channel=telemetry.get("source_channel"))

if not cards:
    st.info("No incidents recorded in the operational database.")
else:
    table_data = []
    for c in cards:
        table_data.append(
            {
                "Thời gian": c.last_seen_at[:19].replace("T", " "),
                "Mức độ": c.severity,
                "Sự việc ID": c.incident_id,
                "Loại sự việc": c.event_type,
                "Thủ phạm": c.threat_actor or "-",
                "CVE": ", ".join(c.cves) if c.cves else "-",
                "Sản phẩm": ", ".join(c.affected_products[:3]) if c.affected_products else "-",
                "Link nguồn": c.source_url
                or (f"Message #{c.source_message_id}" if c.source_message_id else "-"),
            }
        )

    st.dataframe(
        table_data,
        column_config={
            "Link nguồn": st.column_config.LinkColumn(
                "Link nguồn",
                help="Bấm để đối chiếu trực tiếp tin nhắn gốc trên kênh nguồn",
            )
        },
        use_container_width=True,
    )

    for card in cards[:20]:
        with st.expander(f"[{card.severity}] {card.incident_id} — {card.event_type}"):
            st.text(f"Thời gian phát hiện: {card.first_seen_at}")
            st.text(f"Cập nhật lần cuối: {card.last_seen_at}")
            st.text(f"Quan sát: {card.observation_count} | Hiệu chỉnh: {card.revision_count}")
            if card.threat_actor:
                st.text(f"Thủ phạm / Threat Actor: {card.threat_actor}")
            if card.cves:
                st.text(f"Mã CVE: {', '.join(card.cves)}")
            if card.affected_products:
                st.text(f"Sản phẩm: {', '.join(card.affected_products)}")
            if card.targets:
                st.text(f"Mục tiêu: {', '.join(card.targets)}")
            if card.source_url:
                st.text(f"Link nguồn: {card.source_url}")
            elif card.source_message_id:
                st.text(f"Source Message ID: #{card.source_message_id}")
            if card.evidence_summary:
                st.text("Bằng chứng trích xuất:")
                for ev in card.evidence_summary:
                    st.text(f"- {ev}")
