"""Controlled configuration editing for declared TOML bundle members."""

from __future__ import annotations

import os
from difflib import unified_diff
from pathlib import Path
from typing import Any

import streamlit as st

from mti_digest.configuration import loader as config_loader
from ui._lib import checkout as checkout_lib
from ui._lib import operations as operations_lib
from ui._lib.config_bundle import (
    declared_members,
    is_safe_config_text,
    parse_toml_doc,
    read_bundle_file,
    update_toml_parameters,
)
from ui._lib.contracts import UiOperation, UiResult
from ui._lib.docs import doc_help
from ui._lib.output import render_result
from ui._lib.profiles_manager import load_profiles, resolve_profile_config_path
from ui._lib.redaction import redact_text

_DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "production.toml"
_ACTIVATION_OPTIONS = {
    "Scheduled": operations_lib.ActivationMode.SCHEDULED,
    "Immediate": operations_lib.ActivationMode.IMMEDIATE,
}

st.header("Config bundle")
st.caption("Declared TOML members can be validated and activated after confirmation.")

profiles = load_profiles()
profile_map = {p.id: p for p in profiles}
profile_keys = list(profile_map.keys())

selected_profile_id = st.radio(
    "Chọn Channel Profile cấu hình:",
    options=profile_keys,
    format_func=lambda pid: f"{profile_map[pid].name} ({pid.upper()})"
    if pid in profile_map
    else pid,
    horizontal=True,
    key="config_bundle_profile_selector",
)

target_profile = profile_map.get(selected_profile_id)
_CONFIG_PATH = (
    resolve_profile_config_path(target_profile)
    if target_profile is not None
    else _DEFAULT_CONFIG_PATH
)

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

doc_struct = parse_toml_doc(original_content, member)

with st.container(border=True):
    st.write(f"### {doc_struct.title}")
    if doc_struct.summary:
        st.write(f"**Vai trò quản lý:** {doc_struct.summary}")

updated_params: dict[str, Any] = {}

if doc_struct.parameters:
    with st.expander("⚙️ Chỉnh sửa từng thông số cấu hình", expanded=True):
        st.caption(
            "Chỉnh sửa giá trị trực tiếp dưới từng phần diễn giải. Danh sách có thể chỉnh sửa từng ô riêng biệt."
        )
        for p_idx, param in enumerate(doc_struct.parameters):
            with st.container(border=True):
                st.write(f"**`{param.key}`**")
                if param.doc:
                    st.write(f"*{param.doc}*")

                if param.value_type == "list":
                    items = list(param.value) if isinstance(param.value, list) else []
                    new_items: list[Any] = []
                    if items:
                        cols = st.columns(2)
                        for idx, itm in enumerate(items):
                            with cols[idx % 2]:
                                val_input = st.text_input(
                                    f"{param.key} [{idx + 1}]",
                                    value=str(itm),
                                    key=f"p_{member}_{p_idx}_{param.key}_{idx}",
                                )
                                if val_input.strip():
                                    new_items.append(val_input.strip())

                    new_extra = st.text_input(
                        f"➕ Thêm mục mới vào {param.name}",
                        value="",
                        key=f"p_{member}_{p_idx}_{param.key}_new",
                    )
                    if new_extra.strip():
                        new_items.append(new_extra.strip())

                    if new_items != [str(x) for x in items]:
                        updated_params[param.key] = new_items
                else:
                    curr_val_str = str(param.value) if param.value is not None else ""
                    val_str = st.text_input(
                        f"Giá trị cho {param.key}",
                        value=curr_val_str,
                        key=f"p_{member}_{p_idx}_{param.key}",
                    )
                    clean_str = val_str.strip()
                    if param.value_type == "int":
                        try:
                            updated_val: Any = int(clean_str)
                        except ValueError:
                            updated_val = param.value
                    elif param.value_type == "float":
                        try:
                            updated_val = float(clean_str)
                        except ValueError:
                            updated_val = param.value
                    elif param.value_type == "bool":
                        updated_val = clean_str.lower() in ("true", "1", "yes")
                    else:
                        updated_val = clean_str

                    if updated_val != param.value:
                        updated_params[param.key] = updated_val

if updated_params:
    proposed_content = update_toml_parameters(original_content, updated_params)
else:
    proposed_content = original_content

with st.expander(
    "📄 Bản thảo TOML & Khác biệt đã thẩm định (Xem trước / Nâng cao)", expanded=False
):
    content = st.text_area(
        "TOML member",
        value=proposed_content,
        height=320,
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
            height=200,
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
