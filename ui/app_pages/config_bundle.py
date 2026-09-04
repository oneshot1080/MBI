"""Config bundle page: all TOML files plus typed validation."""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from ui._lib.cli_runner import format_command, run_cli
from ui._lib.config_bundle import BUNDLE_FILES
from ui._lib.output import render_result
from ui._lib.secrets import secret_presence

st.header("Config bundle")

config_path = Path(str(st.session_state.get("config_path", "config/production.toml")))
st.caption(f"Entrypoint: {config_path}")


with st.container(border=True):
    st.subheader("Secret presence")
    st.caption("Only set or missing flags are shown; values are never printed.")
    presence = secret_presence(dict(os.environ))
    st.table([{"Variable": name, "Status": presence[name]} for name in presence])


with st.container(border=True):
    st.subheader("Typed validation")
    st.caption(format_command(["validate", "--config", str(config_path)]))
    if st.button("Run validation", icon=":material/play_arrow:", key="config_validate"):
        with st.spinner("Validating configuration..."):
            result = run_cli(["validate", "--config", str(config_path)])
        render_result(result)

for name in BUNDLE_FILES:
    with st.expander(f"Bundle file: {name}"):
        st.caption("Source text is intentionally not rendered in the admin UI.")
