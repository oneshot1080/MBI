"""Streamlit admin UI entrypoint for MTI Security Digest operations."""

from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="MTI admin", page_icon=":material/shield:", layout="wide")

_DEFAULT_CONFIG = "config/production.toml"
_DEFAULT_ENV_FILE = ".env"
_DEFAULT_STATE_DIR = os.environ.get("MTI_STATE_DIR", "/var/lib/mti-digest")

st.session_state.setdefault("config_path", _DEFAULT_CONFIG)
st.session_state.setdefault("env_file", _DEFAULT_ENV_FILE)
st.session_state.setdefault("state_dir", _DEFAULT_STATE_DIR)
st.session_state.setdefault("state_db_override", "")

with st.sidebar:
    st.header("Connection")
    st.text_input("Config path", key="config_path")
    st.text_input("Environment file", key="env_file")
    st.text_input("State directory", key="state_dir")
    st.text_input(
        "State database override",
        key="state_db_override",
        help="Optional explicit sqlite path for incident audit commands.",
    )
    st.caption("Secrets are read from process environment only.")
    st.caption(
        "Run locally: uv run streamlit run ui/streamlit_app.py --server.address localhost --server.port 8501"
    )

pages = st.navigation(
    {
        "Monitor": [
            st.Page("app_pages/overview.py", title="Overview", icon=":material/dashboard:"),
            st.Page("app_pages/incidents.py", title="Incidents", icon=":material/group:"),
            st.Page(
                "app_pages/reports.py", title="Reports and manifests", icon=":material/description:"
            ),
        ],
        "Manage": [
            st.Page("app_pages/config_bundle.py", title="Config bundle", icon=":material/tune:"),
            st.Page("app_pages/operations.py", title="Operations", icon=":material/play_arrow:"),
            st.Page("app_pages/maintenance.py", title="Maintenance", icon=":material/handyman:"),
        ],
    },
    position="sidebar",
)

pages.run()
