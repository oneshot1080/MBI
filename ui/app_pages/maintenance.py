"""Maintenance page: long running helper scripts with progress."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import streamlit as st

from ui._lib.contracts import UiResult
from ui._lib.output import render_result
from ui._lib.redaction import redact_result
from ui._lib.secrets import SECRET_NAMES

st.header("Maintenance")
st.caption("Long running tasks. Output appears after the spinner finishes.")

config_path = Path(str(st.session_state.get("config_path", "config/production.toml")))
env_file = Path(str(st.session_state.get("env_file", ".env")))
project_root = Path(__file__).resolve().parents[2]


def _run_script(arguments: list[str]) -> UiResult:
    completed = subprocess.run(
        [sys.executable, *arguments],
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
    )
    secrets = {name: os.environ[name] for name in SECRET_NAMES if os.environ.get(name)}
    return redact_result(completed.returncode, completed.stdout, completed.stderr, secrets)


def _show(result: UiResult) -> None:
    render_result(result)


with st.container(border=True):
    st.subheader("Recent analysis")
    with st.form("analyze_form"):
        limit = st.number_input("Message limit", min_value=1, value=50, step=1)
        output = st.text_input("Output path", value="recent-analysis.md")
        submitted = st.form_submit_button("Start analysis")
    if submitted:
        st.warning("Long running task: reads recent messages without delivery.")
        with st.spinner("Analyzing recent messages..."):
            result = _run_script(
                [
                    "scripts/analyze_recent_mti.py",
                    "--config",
                    str(config_path),
                    "--env-file",
                    str(env_file),
                    "--limit",
                    str(int(limit)),
                    "--output",
                    output,
                ]
            )
        _show(result)

with st.container(border=True):
    st.subheader("Unread export")
    with st.form("export_form"):
        export_output = st.text_input("Output path", value="unread-export.md")
        submitted_export = st.form_submit_button("Start export")
    if submitted_export:
        st.warning("Long running task: fetches unread messages.")
        with st.spinner("Exporting unread messages..."):
            result = _run_script(
                [
                    "scripts/export_unread_mti.py",
                    "--config",
                    str(config_path),
                    "--env-file",
                    str(env_file),
                    "--output",
                    export_output,
                ]
            )
        _show(result)

with st.container(border=True):
    st.subheader("Production readiness")
    with st.form("readiness_form"):
        mode = st.selectbox("Check mode", ["local", "runtime", "full"], key="readiness_mode")
        submitted_readiness = st.form_submit_button("Run readiness checks")
    if submitted_readiness:
        with st.spinner("Checking production readiness..."):
            result = _run_script(
                [
                    "scripts/check_production_readiness.py",
                    mode,
                    "--config",
                    str(config_path),
                ]
            )
        _show(result)

with st.container(border=True):
    st.subheader("Quality gate")
    st.caption("Runs ruff, format check, mypy, and pytest.")
    if st.button("Run quality gate", icon=":material/science:", key="maintenance_quality"):
        st.warning("Long running task: full repository checks.")
        with st.spinner("Running quality gate..."):
            result = _run_script(["scripts/validate_quality.py"])
        _show(result)
