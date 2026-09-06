"""Overview page: fixed status action with stable contextual help."""

from __future__ import annotations

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.docs import doc_help
from ui._lib.incident_feed import get_source_and_vendor_status
from ui._lib.output import render_result
from ui._lib.profiles_manager import load_profiles

_CONFIG_PATH = "config/production.toml"

st.header("Overview")
st.caption(
    "Committed checkpoint and service health are verified through the operations runner.",
    help=doc_help("overview.checkpoint"),
)

# Thống kê tổng quan các Profile
profiles = load_profiles()
st.subheader("Channel Profiles Telemetry")
cols = st.columns(len(profiles))
for col, prof in zip(cols, profiles):
    with col:
        with st.container(border=True):
            st.text(f"Profile: {prof.name} ({prof.id.upper()})")
            st.text(f"Miền: {prof.domain}")
            telem = get_source_and_vendor_status(profile_id=prof.id)
            st.text(f"Checkpoint: #{telem['source_checkpoint']}")
            st.text(
                f"Sự việc: {telem['total_incidents']} | Quan sát: {telem['total_observations']}"
            )
            st.text(f"Kênh: {telem['source_channel']}")
            st.text(f"AI: {telem['analyzer_vendor']} ({telem['analyzer_model']})")

st.divider()

profile_keys = [p.id for p in profiles]
profile_map = {p.id: p for p in profiles}
selected_profile_id = st.radio(
    "Target profile for service status:",
    options=profile_keys,
    format_func=lambda pid: f"{profile_map[pid].name} ({pid.upper()})"
    if pid in profile_map
    else pid,
    horizontal=True,
    key="overview_target_profile",
)

if st.button(
    "Check service status",
    icon=":material/monitoring:",
    key="overview_status",
    help=doc_help("overview.status"),
):
    with st.spinner("Checking service status..."):
        render_result(run_cli(["status", "--profile", selected_profile_id]))
