"""Overview page: checkpoint, manifests, deployment plan, and mode."""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from ui._lib.cli_runner import run_cli
from ui._lib.config_bundle import resolve_state_dir, summarize_config
from ui._lib.contracts import UiResult
from ui._lib.output import render_result
from ui._lib.state_browser import list_manifests

st.header("Overview")

config_path = Path(str(st.session_state.get("config_path", "config/production.toml")))


@st.cache_data(ttl=60)
def _cached_summary(config_path_str: str) -> dict[str, str]:
    return summarize_config(Path(config_path_str), dict(os.environ))


@st.cache_data(ttl=60)
def _cached_status(config_path_str: str) -> UiResult:
    return run_cli(["status", "--config", config_path_str])


try:
    summary = _cached_summary(str(config_path))
except Exception as error:
    st.error(f"Configuration cannot be loaded: {type(error).__name__}")
else:
    with st.container(border=True):
        st.subheader("Service mode")
        st.metric("Mode", summary["mode"])
        st.metric("Incident mode", summary["incident_mode"])
        st.caption(f"State directory: {summary['state_directory']}")

status = _cached_status(str(config_path))
with st.container(border=True):
    st.subheader("Checkpoint and manifests")
    render_result(status)

state_dir = resolve_state_dir(str(st.session_state.get("state_dir", "")), dict(os.environ))
manifests = list_manifests(state_dir)
with st.container(border=True):
    st.subheader("Recent manifests")
    if not manifests:
        st.caption("No manifests found.")
    else:
        st.table([{"Manifest": item.name} for item in manifests[:10]])

with st.container(border=True):
    st.subheader("Deployment plan")
    try:
        from mti_digest.configuration.loader import load_production_config
        from mti_digest.deployment.systemd_compiler import SystemdCompiler

        config = load_production_config(config_path, dict(os.environ))
        plan = SystemdCompiler().compile(config)
        st.metric("Units", str(len(plan.units)))
        st.table([{"Unit": unit.name} for unit in plan.units])
    except Exception as error:
        st.error(f"Deployment plan cannot be compiled: {type(error).__name__}")
