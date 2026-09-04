"""Incidents page: audit-safe incident query with stable contextual help."""

from __future__ import annotations

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.docs import doc_help
from ui._lib.output import render_result

_CONFIG_PATH = "config/production.toml"

st.header("Incidents")
st.caption(
    "Audit-safe incident status query across registered components.",
    help=doc_help("incidents.status"),
)

if st.button(
    "Load incident status",
    icon=":material/refresh:",
    key="incident_status",
    help=doc_help("incidents.status"),
):
    with st.spinner("Loading incident status..."):
        render_result(run_cli(["incident-status", "--config", _CONFIG_PATH, "--limit", "50"]))
