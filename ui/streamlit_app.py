"""Streamlit admin UI entrypoint for MTI Security Digest operations."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="MBI admin", page_icon=":material/shield:", layout="wide")

with st.sidebar:
    st.header("MBI admin")
    st.caption("Operational console for MB Intelligence (MTI Security & SNI Service).")

pages = st.navigation(
    {
        "Monitor": [
            st.Page("app_pages/overview.py", title="Overview", icon=":material/dashboard:"),
            st.Page("app_pages/incidents.py", title="Incidents", icon=":material/group:"),
            st.Page(
                "app_pages/reports.py", title="Reports and manifests", icon=":material/description:"
            ),
        ],
        "Control": [
            st.Page("app_pages/profiles.py", title="Channel profiles", icon=":material/hub:"),
            st.Page("app_pages/config_bundle.py", title="Config bundle", icon=":material/tune:"),
            st.Page("app_pages/rules.py", title="Security rules", icon=":material/rule:"),
            st.Page(
                "app_pages/prompts.py", title="Vendors & Prompts", icon=":material/psychology:"
            ),
            st.Page("app_pages/operations.py", title="Operations", icon=":material/play_arrow:"),
            st.Page("app_pages/maintenance.py", title="Maintenance", icon=":material/handyman:"),
        ],
        "Learn": [
            st.Page("app_pages/docs.py", title="Docs", icon=":material/menu_book:"),
        ],
    },
    position="sidebar",
)

pages.run()
