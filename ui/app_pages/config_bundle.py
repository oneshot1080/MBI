"""Controlled configuration editing for declared TOML bundle members."""

from __future__ import annotations

import os
from difflib import unified_diff
from pathlib import Path

import streamlit as st

from ui._lib import checkout as checkout_lib
from ui._lib.checkout import save_config_change
from ui._lib.config_bundle import declared_members, is_safe_config_text, read_bundle_file
from ui._lib.contracts import UiOperation, UiResult
from ui._lib.output import render_result
from ui._lib.redaction import redact_text

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "production.toml"
_ACTIVATION_OPTIONS = ("Activate validated change",)

st.header("Config bundle")
st.caption("Declared TOML members can be validated and activated after confirmation.")

environ = os.environ
try:
    member = st.selectbox("Configuration member", declared_members(_CONFIG_PATH))
    original_content = read_bundle_file(_CONFIG_PATH, member)
    safe_original_content = is_safe_config_text(original_content, environ)
except Exception:
    st.error("Configuration bundle could not be loaded.")
    st.stop()

if not safe_original_content:
    st.error("Configuration content cannot be displayed.")
    st.stop()

content = st.text_area("TOML member", value=original_content, height=360)
if is_safe_config_text(content, environ):
    difference = "\n".join(
        unified_diff(
            original_content.splitlines(),
            content.splitlines(),
            fromfile="current",
            tofile="proposed",
            lineterm="",
        )
    )
    st.text_area(
        "Validated difference",
        value=redact_text(difference, environ),
        height=220,
        disabled=True,
    )
else:
    st.error("Configuration content cannot be displayed.")

if st.button("Validate proposed change"):
    try:
        checkout_lib.validate_config_change(_CONFIG_PATH.parents[1], member, content, environ)
    except Exception:
        st.error("Configuration validation failed.")
    else:
        st.success("Configuration validation completed.")

with st.form("config_change"):
    st.selectbox("Activation", _ACTIVATION_OPTIONS)
    confirmed = st.checkbox("I confirm this validated change should be activated")
    submitted = st.form_submit_button("Save validated change")

if submitted and confirmed and is_safe_config_text(content, environ):
    try:
        save_config_change(_CONFIG_PATH.parents[1], member, content, environ)
    except Exception:
        render_result(UiResult(UiOperation.VALIDATE, succeeded=False))
    else:
        render_result(UiResult(UiOperation.VALIDATE, succeeded=True))
        st.success("Validated configuration change was activated.")
elif submitted and not confirmed:
    st.error("Confirmation is required before activation.")
