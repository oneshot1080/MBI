"""Overview page: fixed status action with stable contextual help."""

from __future__ import annotations

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.docs import doc_help
from ui._lib.output import render_result

_CONFIG_PATH = "config/production.toml"

st.header("Overview")
st.caption(
    "Committed checkpoint and service health are verified through the operations runner.",
    help=doc_help("overview.checkpoint"),
)

if st.button(
    "Check service status",
    icon=":material/monitoring:",
    key="overview_status",
    help=doc_help("overview.status"),
):
    with st.spinner("Checking service status..."):
        render_result(run_cli(["status", "--config", _CONFIG_PATH]))
