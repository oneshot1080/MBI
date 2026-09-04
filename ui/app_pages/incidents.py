"""Incidents page: audit commands without raw message text."""

from __future__ import annotations

import os
import re
from pathlib import Path

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.config_bundle import summarize_config
from ui._lib.output import render_result

st.header("Incidents")
st.caption("Read only audit view. Raw message text is never shown.")

config_path = Path(str(st.session_state.get("config_path", "config/production.toml")))
state_db = str(st.session_state.get("state_db_override", "")).strip()


def _base_args() -> list[str]:
    if state_db:
        return ["--state-db", state_db]
    return ["--config", str(config_path)]


try:
    summary = summarize_config(config_path, dict(os.environ))
    mode = summary["incident_mode"]
except Exception:
    mode = "unknown"

with st.container(border=True):
    st.subheader("Incident mode")
    st.metric("Mode", mode)


def _parse_outbox(output: str) -> tuple[str, str]:
    match = re.search(r"pending=(\d+)\s+ambiguous=(\d+)", output)
    if match:
        return (match.group(1), match.group(2))
    return ("unknown", "unknown")


with st.container(border=True):
    st.subheader("Incident status")
    with st.form("incident_status_form"):
        limit = st.number_input("Summary count", min_value=1, max_value=200, value=50)
        submitted = st.form_submit_button("Load incident status")
    if submitted:
        with st.spinner("Loading incident status..."):
            result = run_cli(["incident-status", *_base_args(), "--limit", str(int(limit))])
        render_result(result)
        if result.exit_code == 0:
            pending, ambiguous = _parse_outbox(result.stdout)
            with st.container(horizontal=True):
                st.metric("Pending outbox", pending)
                st.metric("Ambiguous outbox", ambiguous)

with st.container(border=True):
    st.subheader("Incident detail")
    with st.form("incident_show_form"):
        incident_id = st.text_input("Exact incident id", value="", key="incident_id")
        submitted_show = st.form_submit_button("Show incident")
    if submitted_show:
        if not incident_id.strip():
            st.warning("Enter an exact incident id.")
        else:
            with st.spinner("Loading incident..."):
                result = run_cli(
                    ["incident-show", *_base_args(), "--incident-id", incident_id.strip()]
                )
            render_result(result)

with st.container(border=True):
    st.subheader("Observation explanation")
    with st.form("incident_explain_form"):
        message_id = st.number_input("Exact source message id", min_value=1, value=1, step=1)
        submitted_explain = st.form_submit_button("Explain observation")
    if submitted_explain:
        with st.spinner("Explaining observation..."):
            result = run_cli(
                ["incident-explain", *_base_args(), "--message-id", str(int(message_id))]
            )
        render_result(result)
