"""Operations page: safe CLI operations with two-step confirmation."""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from ui._lib.cli_runner import format_command, run_cli
from ui._lib.contracts import UiResult
from ui._lib.output import render_result

st.header("Operations")

config_path = Path(str(st.session_state.get("config_path", "config/production.toml")))


def _show_result(result: UiResult) -> None:
    render_result(result)


def _service_mode() -> str:
    try:
        from mti_digest.configuration.loader import load_production_config

        return str(load_production_config(config_path, dict(os.environ)).service.mode)
    except Exception:
        return "unknown"


with st.container(border=True):
    st.subheader("Read only operations")
    with st.form("readonly_operations"):
        submitted = st.form_submit_button("Run status", icon=":material/monitoring:")
    if submitted:
        with st.spinner("Loading status..."):
            result = run_cli(["status", "--config", str(config_path)])
        _show_result(result)
    if st.button("Run validate", icon=":material/play_arrow:", key="ops_validate"):
        with st.spinner("Validating..."):
            result = run_cli(["validate", "--config", str(config_path)])
        _show_result(result)
    if st.button("Run delivery probe", icon=":material/send:", key="ops_probe"):
        st.caption(format_command(["probe-delivery", "--config", str(config_path)]))
        with st.spinner("Probing delivery..."):
            result = run_cli(["probe-delivery", "--config", str(config_path)])
        _show_result(result)

with st.container(border=True):
    st.subheader("Batch run")
    dry_run = st.checkbox("Dry run", value=True, key="ops_dry_run")
    confirm_run = st.checkbox(
        "I understand this batch may deliver and move the checkpoint",
        value=False,
        key="ops_confirm_run",
    )
    argv = ["run", "--config", str(config_path)]
    if dry_run:
        argv.append("--dry-run")
    st.caption(format_command(argv))
    if st.button("Start batch run", icon=":material/play_arrow:", key="ops_run"):
        if not dry_run and not confirm_run:
            st.warning("Confirm the checkbox to start a real batch.")
        else:
            with st.spinner("Running batch..."):
                result = run_cli(argv)
            _show_result(result)

with st.container(border=True):
    st.subheader("Realtime")
    mode = _service_mode()
    st.caption(f"Service mode: {mode}")
    if mode != "realtime":
        st.info("Realtime is disabled unless service mode is realtime, same as the CLI guard.")
    if st.button(
        "Start realtime",
        icon=":material/play_arrow:",
        key="ops_realtime",
        disabled=(mode != "realtime"),
    ):
        with st.spinner("Starting realtime..."):
            result = run_cli(["realtime", "--config", str(config_path)])
        _show_result(result)

with st.container(border=True):
    st.subheader("Dangerous operations")
    st.caption("Bootstrap, rebase, and migrate-state change state and need confirmation.")
    confirm_danger = st.checkbox(
        "I understand the checkpoint and delivery impact",
        value=False,
        key="ops_confirm_danger",
    )
    st.caption(format_command(["bootstrap", "--config", str(config_path)]))
    if st.button("Run bootstrap", icon=":material/warning:", key="ops_bootstrap"):
        if not confirm_danger:
            st.warning("Confirm the impact checkbox first.")
        else:
            with st.spinner("Bootstrapping..."):
                result = run_cli(["bootstrap", "--config", str(config_path)])
            _show_result(result)
    with st.form("rebase_form"):
        limit = st.number_input("Recent replay limit", min_value=1, value=75, step=1)
        submitted_rebase = st.form_submit_button("Rebase recent window")
    if submitted_rebase:
        st.caption(
            f"uv run python scripts/rebase_recent_mti.py --config {config_path} --limit {int(limit)}"
        )
        if not confirm_danger:
            st.warning("Confirm the impact checkbox first.")
        else:
            st.info("Run the printed rebase command from an approved shell.")
    with st.form("migrate_form"):
        source = st.text_input("Legacy source directory", value="", key="migrate_source")
        backup = st.text_input("Verified backup archive", value="", key="migrate_backup")
        output = st.text_input("Target sqlite path", value="", key="migrate_output")
        submitted_migrate = st.form_submit_button("Show migrate command")
    if submitted_migrate:
        argv_migrate = [
            "migrate-state",
            "--config",
            str(config_path),
            "--source",
            source or "<source>",
            "--backup",
            backup or "<backup>",
            "--output",
            output or "<output>",
        ]
        st.caption(format_command(argv_migrate))
        if not confirm_danger:
            st.warning("Confirm the impact checkbox first.")
        elif source and backup and output:
            with st.spinner("Migrating state..."):
                result = run_cli(argv_migrate)
                _show_result(result)
