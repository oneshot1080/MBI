"""Operations page: fixed admin actions with allowlisted summaries."""

from __future__ import annotations

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.contracts import UiResult
from ui._lib.output import render_result

_CONFIG_PATH = "config/production.toml"

st.header("Operations")


def _show_result(result: UiResult) -> None:
    render_result(result)


with st.container(border=True):
    st.subheader("Read only operations")
    if st.button("Run status", icon=":material/monitoring:", key="ops_status"):
        with st.spinner("Loading status..."):
            _show_result(run_cli(["status", "--config", _CONFIG_PATH]))
    if st.button("Run validate", icon=":material/play_arrow:", key="ops_validate"):
        with st.spinner("Validating..."):
            _show_result(run_cli(["validate", "--config", _CONFIG_PATH]))
    if st.button("Run delivery probe", icon=":material/send:", key="ops_probe"):
        with st.spinner("Probing delivery..."):
            _show_result(run_cli(["probe-delivery", "--config", _CONFIG_PATH]))

with st.container(border=True):
    st.subheader("Batch run")
    dry_run = st.checkbox("Dry run", value=True, key="ops_dry_run")
    confirm_run = st.checkbox(
        "I understand this batch may deliver and move the checkpoint",
        value=False,
        key="ops_confirm_run",
    )
    if st.button("Start batch run", icon=":material/play_arrow:", key="ops_run"):
        if not dry_run and not confirm_run:
            st.warning("Confirm the checkbox to start a real batch.")
        else:
            arguments = ["run", "--config", _CONFIG_PATH]
            if dry_run:
                arguments.append("--dry-run")
            with st.spinner("Running batch..."):
                _show_result(run_cli(arguments))

with st.container(border=True):
    st.subheader("Dangerous operations")
    confirm_danger = st.checkbox(
        "I understand the checkpoint and delivery impact",
        value=False,
        key="ops_confirm_danger",
    )
    if st.button("Run bootstrap", icon=":material/warning:", key="ops_bootstrap"):
        if not confirm_danger:
            st.warning("Confirm the impact checkbox first.")
        else:
            with st.spinner("Bootstrapping..."):
                _show_result(run_cli(["bootstrap", "--config", _CONFIG_PATH]))
