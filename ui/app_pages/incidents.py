"""Incidents page: fixed status action without audit values."""

from __future__ import annotations

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.output import render_result

_CONFIG_PATH = "config/production.toml"

st.header("Incidents")
st.caption("Audit identifiers, message values, and detail views are unavailable in Task 1.")

if st.button("Load incident status", key="incident_status"):
    with st.spinner("Loading incident status..."):
        render_result(run_cli(["incident-status", "--config", _CONFIG_PATH, "--limit", "50"]))
