"""Security rules management page: view, toggle, add, edit, and delete operational rules."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import streamlit as st

from ui._lib import checkout as checkout_lib
from ui._lib import rules_manager
from ui._lib.config_bundle import is_safe_config_text
from ui._lib.docs import doc_help
from ui._lib.profiles_manager import load_profiles

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "production.toml"

st.header("Security rules")
st.caption(
    "Manage operational threat detection rules, priorities, and catalogs with Git audit safety.",
    help=doc_help("config_bundle.member"),
)

profiles = load_profiles()
profile_map = {p.id: p for p in profiles if p.ruleset_file}
profile_keys = list(profile_map.keys())

selected_pid = st.selectbox(
    "Bộ quy tắc (Ruleset Profile)",
    profile_keys,
    format_func=lambda pid: f"{profile_map[pid].name}: {profile_map[pid].ruleset_file} ({profile_map[pid].domain})",
    key="select_ruleset_profile",
)
selected_profile = profile_map.get(selected_pid, profiles[0])
member_name = selected_profile.ruleset_file
entrypoint = selected_profile.config_file
is_sni = selected_profile.is_service_domain

environ = os.environ
try:
    rule_file = _CONFIG_PATH.parent / member_name
    original_content = rule_file.read_text(encoding="utf-8")
    if not is_safe_config_text(original_content, environ):
        st.error("Configuration content cannot be displayed.")
        st.stop()
    rules_doc = rules_manager.load_rules_doc(original_content)
except Exception:
    st.error("Could not load security rules.")
    st.stop()

rules_list = rules_manager.get_rules(rules_doc)
catalogs = rules_manager.get_catalogs(rules_doc)
priorities = rules_manager.get_priorities(rules_doc)

enabled_count = sum(1 for r in rules_list if r.get("enabled", False))
critical_high_count = sum(1 for r in rules_list if r.get("priority") in ("critical", "high"))

st.text(
    f"Profile: {member_name} | Total rules: {len(rules_list)} | Enabled: {enabled_count} | "
    f"Critical/High: {critical_high_count} | Catalogs: {len(catalogs)}"
)
st.divider()

tab_list, tab_add, tab_edit, tab_catalogs = st.tabs(
    [
        "Danh sách quy tắc",
        "Thêm quy tắc mới",
        "Chỉnh sửa / Xoá quy tắc",
        "Danh mục (Catalogs)",
    ]
)

# TAB 1: DANH SÁCH QUY TẮC
with tab_list:
    filter_prio = st.selectbox(
        "Lọc theo mức độ ưu tiên", ["Tất cả"] + priorities, key="rules_filter_prio"
    )
    search_rule = (
        st.text_input("Tìm kiếm theo ID hoặc nội dung quy tắc", key="rules_search").lower().strip()
    )

    filtered_rules = [
        r
        for r in rules_list
        if (filter_prio == "Tất cả" or r.get("priority") == filter_prio)
        and (
            not search_rule
            or search_rule in r.get("id", "").lower()
            or search_rule in r.get("description", "").lower()
        )
    ]

    st.write(f"Hiển thị {len(filtered_rules)} / {len(rules_list)} quy tắc:")

    for r in filtered_rules:
        r_id = r.get("id", "")
        r_prio = r.get("priority", "medium")
        r_enabled = r.get("enabled", True)
        r_desc = r.get("description", "")
        r_crit = r.get("criteria", {})

        status_text = "Enabled" if r_enabled else "Disabled"
        with st.expander(f"[{r_prio.upper()}] {r_id} — {status_text}"):
            st.text(f"Mô tả: {r_desc}")
            if r_crit:
                st.text("Tiêu chí phát hiện:")
                for k, v in r_crit.items():
                    if isinstance(v, list):
                        st.text(f"- {k}: {', '.join(str(item) for item in v)}")
                    else:
                        st.text(f"- {k}: {v}")

# TAB 2: THÊM QUY TẮC MỚI
with tab_add:
    st.subheader("Tạo mới quy tắc giám sát")
    with st.form("add_rule_form"):
        new_id = st.text_input("Rule ID (ví dụ: service-outage-core)")
        new_prio = st.selectbox("Mức độ ưu tiên (Priority)", priorities)
        new_enabled = st.checkbox("Kích hoạt ngay (Enabled)", value=True)
        new_desc = st.text_area(
            "Mô tả quy tắc (Description)", placeholder="Mô tả hành vi hoặc dấu hiệu..."
        )

        cvss_str = st.text_input("CVSS tối thiểu (để trống nếu không yêu cầu, ví dụ: 7.0)", "")
        impact_terms_raw = st.text_input(
            "Từ khoá tác động (phân cách bằng dấu phẩy, e.g. RCE, sập app)", ""
        )
        catalog_choices = ["None"] + list(catalogs.keys())
        selected_catalog = st.selectbox("Product Catalog liên kết (tuỳ chọn)", catalog_choices)
        security_terms_raw = st.text_input(
            "Từ khoá an ninh/sự cố (phân cách bằng dấu phẩy, e.g. breach, lỗi)", ""
        )

        confirmed_add = st.checkbox("Xác nhận lưu quy tắc mới vào hệ thống và commit kiểm toán Git")
        submit_add = st.form_submit_button("Thêm và lưu quy tắc")

    if submit_add:
        if not confirmed_add:
            st.warning("Vui lòng xác nhận trước khi lưu.")
        elif not new_id.strip() or not new_desc.strip():
            st.error("Rule ID và mô tả không được để trống.")
        else:
            try:
                criteria_payload: dict[str, Any] = {}
                if cvss_str.strip():
                    criteria_payload["cvss_min"] = float(cvss_str.strip())
                if selected_catalog != "None":
                    criteria_payload["product_catalog"] = selected_catalog
                if impact_terms_raw.strip():
                    criteria_payload["impact_terms"] = [
                        t.strip() for t in impact_terms_raw.split(",") if t.strip()
                    ]
                if security_terms_raw.strip():
                    criteria_payload["security_event_terms"] = [
                        t.strip() for t in security_terms_raw.split(",") if t.strip()
                    ]

                updated_doc = rules_manager.add_rule(
                    rules_doc,
                    rule_id=new_id.strip(),
                    priority=new_prio,
                    description=new_desc.strip(),
                    enabled=new_enabled,
                    criteria=criteria_payload,
                )
                serialized = rules_manager.serialize_rules(updated_doc)
                if not is_safe_config_text(serialized, environ):
                    st.error("Configuration content cannot be displayed.")
                    st.stop()
                checkout_dir = _CONFIG_PATH.parents[1]
                preview = checkout_lib.validate_config_change(
                    checkout_dir, member_name, serialized, environ, entrypoint=entrypoint
                )
                change = checkout_lib.save_config_change(
                    checkout_dir, member_name, serialized, environ, entrypoint=entrypoint
                )
                st.success("Configuration change was committed successfully.")
                st.write(f"Commit Git: {change.commit[:8]} | Bundle hash: {change.bundle_hash[:8]}")
            except Exception:
                st.error("Configuration validation failed.")

# TAB 3: CHỈNH SỬA / XOÁ QUY TẮC
with tab_edit:
    st.subheader("Chỉnh sửa hoặc Xoá quy tắc hiện có")
    rule_ids = [r.get("id", "") for r in rules_list if r.get("id")]
    if not rule_ids:
        st.info("Không có quy tắc nào để chỉnh sửa.")
    else:
        target_rule_id = st.selectbox("Chọn quy tắc cần chỉnh sửa", rule_ids)
        target_rule = rules_manager.get_rule_by_id(rules_doc, target_rule_id) or {}
        target_crit = target_rule.get("criteria", {})

        with st.form("edit_rule_form"):
            edit_prio = st.selectbox(
                "Mức độ ưu tiên (Priority)",
                priorities,
                index=(
                    priorities.index(target_rule.get("priority", "medium"))
                    if target_rule.get("priority") in priorities
                    else 0
                ),
            )
            edit_enabled = st.checkbox(
                "Trạng thái kích hoạt (Enabled)", value=bool(target_rule.get("enabled", True))
            )
            edit_desc = st.text_area(
                "Mô tả quy tắc (Description)", value=target_rule.get("description", "")
            )

            cvss_curr_val = str(target_crit.get("cvss_min", ""))
            edit_cvss_str = st.text_input("CVSS tối thiểu", value=cvss_curr_val)

            confirmed_edit = st.checkbox("Xác nhận cập nhật quy tắc này")
            submit_edit = st.form_submit_button("Lưu thay đổi quy tắc")

        if submit_edit:
            if not confirmed_edit:
                st.warning("Vui lòng xác nhận trước khi lưu.")
            else:
                try:
                    new_crit = dict(target_crit)
                    if edit_cvss_str.strip():
                        new_crit["cvss_min"] = float(edit_cvss_str.strip())
                    elif "cvss_min" in new_crit:
                        del new_crit["cvss_min"]

                    updated_doc = rules_manager.update_rule(
                        rules_doc,
                        rule_id=target_rule_id,
                        priority=edit_prio,
                        description=edit_desc,
                        enabled=edit_enabled,
                        criteria=new_crit,
                    )
                    serialized = rules_manager.serialize_rules(updated_doc)
                    if not is_safe_config_text(serialized, environ):
                        st.error("Configuration content cannot be displayed.")
                        st.stop()
                    checkout_dir = _CONFIG_PATH.parents[1]
                    preview = checkout_lib.validate_config_change(
                        checkout_dir, member_name, serialized, environ, entrypoint=entrypoint
                    )
                    change = checkout_lib.save_config_change(
                        checkout_dir, member_name, serialized, environ, entrypoint=entrypoint
                    )
                    st.success("Configuration change was committed successfully.")
                    st.write(f"Commit Git: {change.commit[:8]}")
                except Exception:
                    st.error("Configuration validation failed.")

        st.divider()
        st.subheader("Xoá quy tắc")
        with st.form("delete_rule_form"):
            st.write(f"Xoá quy tắc: {target_rule_id}")
            confirmed_del = st.checkbox("Tôi xác nhận muốn xoá vĩnh viễn quy tắc này")
            submit_del = st.form_submit_button("Xoá quy tắc này")

        if submit_del:
            if not confirmed_del:
                st.warning("Vui lòng xác nhận trước khi lưu.")
            else:
                try:
                    updated_doc = rules_manager.delete_rule(rules_doc, target_rule_id)
                    serialized = rules_manager.serialize_rules(updated_doc)
                    if not is_safe_config_text(serialized, environ):
                        st.error("Configuration content cannot be displayed.")
                        st.stop()
                    checkout_dir = _CONFIG_PATH.parents[1]
                    preview = checkout_lib.validate_config_change(
                        checkout_dir, member_name, serialized, environ, entrypoint=entrypoint
                    )
                    change = checkout_lib.save_config_change(
                        checkout_dir, member_name, serialized, environ, entrypoint=entrypoint
                    )
                    st.success("Configuration change was committed successfully.")
                    st.write(f"Đã xoá quy tắc. Commit Git: {change.commit[:8]}")
                except Exception:
                    st.error("Configuration validation failed.")

# TAB 4: DANH MỤC TỪ KHOÁ (CATALOGS)
with tab_catalogs:
    st.subheader("Danh mục từ khoá & nền tảng giám sát")
    cat_names = list(catalogs.keys())
    if not cat_names:
        st.info("Chưa có danh mục nào được cấu hình.")
    else:
        chosen_cat = st.selectbox("Chọn danh mục", cat_names)
        items = catalogs.get(chosen_cat, [])
        st.write(f"Số lượng mục trong danh mục: {len(items)}")
        st.text(", ".join(str(item) for item in items))
