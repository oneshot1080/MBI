"""Overview page: fixed status action with no persisted values displayed."""

from __future__ import annotations

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.output import render_result

_CONFIG_PATH = "config/production.toml"

st.header("Overview")
st.caption("Persisted configuration, checkpoint, and manifest values are unavailable in Task 1.")

if st.button("Check service status", icon=":material/monitoring:", key="overview_status"):
    with st.spinner("Checking service status..."):
        render_result(run_cli(["status", "--config", _CONFIG_PATH]))
