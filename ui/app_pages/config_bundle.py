"""Configuration page: fixed validation action with no source values displayed."""

from __future__ import annotations

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.output import render_result

_CONFIG_PATH = "config/production.toml"

st.header("Config bundle")
st.caption("Configuration paths, source text, and secret presence are unavailable in Task 1.")

if st.button("Run validation", icon=":material/play_arrow:", key="config_validate"):
    with st.spinner("Validating configuration..."):
        render_result(run_cli(["validate", "--config", _CONFIG_PATH]))
