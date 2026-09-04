"""Reports and manifests page: browse the state directory."""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from ui._lib.config_bundle import resolve_state_dir
from ui._lib.state_browser import list_manifests, list_markdown_files

st.header("Reports and manifests")

state_dir = resolve_state_dir(str(st.session_state.get("state_dir", "")), dict(os.environ))
st.caption(f"State directory: {state_dir}")

reports_dir = state_dir / "reports"
if not reports_dir.is_dir():
    reports_dir = state_dir


@st.cache_data(ttl=60)
def _cached_reports(state_dir_str: str) -> list[str]:
    root = Path(state_dir_str) / "reports"
    if not root.is_dir():
        root = Path(state_dir_str)
    return [item.name for item in list_markdown_files(root)]


@st.cache_data(ttl=60)
def _cached_manifests(state_dir_str: str) -> list[str]:
    return [item.name for item in list_manifests(Path(state_dir_str))]


with st.container(border=True):
    st.subheader("Markdown reports")
    names = _cached_reports(str(state_dir))
    if not names:
        st.caption("No markdown reports found.")
    else:
        selected = st.selectbox("Report file", names, key="report_file")
        if selected:
            st.caption("Report source text is intentionally not rendered in the admin UI.")

with st.container(border=True):
    st.subheader("Manifests")
    manifests = _cached_manifests(str(state_dir))
    if not manifests:
        st.caption("No manifests found.")
    else:
        selected_manifest = st.selectbox("Manifest file", manifests, key="manifest_file")
        if selected_manifest:
            st.caption("Manifest source text is intentionally not rendered in the admin UI.")
