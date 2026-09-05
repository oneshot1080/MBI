"""Controlled configuration editing for declared TOML bundle members."""

from __future__ import annotations

import os
from difflib import unified_diff
from pathlib import Path

import streamlit as st

from mti_digest.configuration import loader as config_loader
from ui._lib import checkout as checkout_lib
from ui._lib import operations as operations_lib
from ui._lib.config_bundle import (
    declared_members,
    get_bundle_file_doc,
    is_safe_config_text,
    read_bundle_file,
)
from ui._lib.contracts import UiOperation, UiResult
from ui._lib.docs import doc_help
from ui._lib.output import render_result
from ui._lib.redaction import redact_text

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "production.toml"
_ACTIVATION_OPTIONS = {
    "Scheduled": operations_lib.ActivationMode.SCHEDULED,
    "Immediate": operations_lib.ActivationMode.IMMEDIATE,
}

st.header("Config bundle")
st.caption("Declared TOML members can be validated and activated after confirmation.")

environ = os.environ
try:
    member = st.selectbox(
        "Configuration member",
        declared_members(_CONFIG_PATH),
        help=doc_help("config_bundle.member"),
    )
    original_content = read_bundle_file(_CONFIG_PATH, member)
    safe_original_content = is_safe_config_text(original_content, environ)
except Exception:
    st.error("Configuration bundle could not be loaded.")
    st.stop()

if not safe_original_content:
    st.error("Configuration content cannot be displayed.")
    st.stop()

doc = get_bundle_file_doc(member)
if doc:
    with st.expander(f"Mô tả & Diễn giải cấu hình ({member})", expanded=True):
        st.write(f"**Chức năng tổng thể:** {doc['summary']}")
        st.write("**Diễn giải từng dòng / tham số quản lý:**")
        for param, desc in doc["parameters"]:
            st.write(f"- `{param}`: {desc}")


content = st.text_area(
    "TOML member",
    value=original_content,
    height=360,
    help=doc_help("config_bundle.content"),
)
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
        help=doc_help("config_bundle.diff"),
    )
else:
    st.error("Configuration content cannot be displayed.")

if st.button("Validate proposed change", help=doc_help("config_bundle.validate")):
    try:
        checkout_lib.validate_config_change(_CONFIG_PATH.parents[1], member, content, environ)
    except Exception:
        st.error("Configuration validation failed.")
    else:
        st.success("Configuration validation completed.")

with st.form("config_change"):
    activation_label = st.selectbox(
        "Activation",
        tuple(_ACTIVATION_OPTIONS),
        help=doc_help("config_bundle.activation"),
    )
    confirmed = st.checkbox(
        "I confirm this validated change should be activated",
        help=doc_help("config_bundle.confirm"),
    )
    submitted = st.form_submit_button(
        "Save validated change",
        help=doc_help("config_bundle.save"),
    )

if submitted and confirmed and is_safe_config_text(content, environ):
    try:
        checkout = _CONFIG_PATH.parents[1]
        change = checkout_lib.save_config_change(checkout, member, content, environ)
    except Exception:
        render_result(UiResult(UiOperation.VALIDATE, succeeded=False))
    else:
        st.success("Configuration change saved.")
        try:
            config = config_loader.load_production_config(_CONFIG_PATH, environ)
            result = operations_lib.activate_config_change(
                checkout,
                change,
                config,
                _ACTIVATION_OPTIONS[activation_label],
            )
        except Exception:
            st.error("Configuration saved, but activation could not be attempted.")
        else:
            if result.outcome is operations_lib.ActivationOutcome.DEPLOYED:
                st.success("Configuration deployed. Scheduled start remains timer-controlled.")
            elif result.outcome is operations_lib.ActivationOutcome.STARTED:
                st.success("Configuration deployed and immediate start completed.")
            elif result.outcome is operations_lib.ActivationOutcome.DEPLOYMENT_FAILED:
                st.error("Configuration saved, but deployment failed. Retry activation.")
            elif result.outcome is operations_lib.ActivationOutcome.DEPLOYED_START_FAILED:
                st.error(
                    "Configuration deployed, but immediate start failed. "
                    "Retry only the immediate start."
                )
            elif result.outcome is operations_lib.ActivationOutcome.DEPLOYED_START_REFUSED:
                st.warning(
                    "Configuration deployed, but immediate start is no longer allowed. "
                    "Retry only the immediate start during an active day and window."
                )
            else:
                st.warning(
                    "Configuration saved, but activation was refused. "
                    "Retry activation during an active day and window."
                )
elif submitted and not confirmed:
    st.error("Confirmation is required before activation.")
