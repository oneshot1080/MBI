"""Channel profiles management page: manage monitoring channels, sources, AI vendors, prompts, and rules."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import streamlit as st

from ui._lib import checkout as checkout_lib
from ui._lib import incident_feed, profiles_manager, rules_manager
from ui._lib import operations as operations_lib
from ui._lib.cli_runner import run_cli
from ui._lib.config_bundle import is_safe_config_text
from ui._lib.docs import doc_help
from ui._lib.output import render_result
from ui._lib.profiles_manager import ChannelProfile

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_DIR = _PROJECT_ROOT / "config"

_CATALOG_FRIENDLY_NAMES: dict[str, str] = {
    "technology_vendors": "Hãng công nghệ & An ninh mạng (Technology Vendors)",
    "payment_partners": "Đối tác thanh toán & Vendors liên kết (Payment Partners)",
    "popular_products": "Sản phẩm phần mềm (Popular Products)",
    "enterprise_platforms": "Nền tảng doanh nghiệp (Enterprise Platforms)",
    "banking_technology": "Công nghệ ngân hàng lõi (Banking Technology)",
    "banking_services": "Dịch vụ ngân hàng (Banking Services)",
    "digital_channels": "Kênh giao dịch số (Digital Channels)",
    "outage_terms": "Từ khoá sự cố & Gián đoạn (Outage Terms)",
    "transaction_error_terms": "Từ khoá lỗi giao dịch (Transaction Errors)",
    "complaint_terms": "Từ khoá khiếu nại (Customer Complaints)",
    "asia_sea_countries": "Quốc gia ưu tiên Châu Á - SEA",
    "sentiment_levels": "Mức độ phản ứng cảm xúc",
    "banking_targets": "Mục tiêu ngân hàng / tài chính",
    "android_platforms": "Nền tảng di động Android",
    "e_wallet_targets": "Ví điện tử mục tiêu",
    "e_id_targets": "Hệ thống định danh điện tử e-ID",
    "public_service_targets": "Cổng dịch vụ công",
}

st.header("Channel profiles")
st.caption(
    "Quản lý độc lập từng kênh giám sát: nguồn tin, checkpoint, mô hình AI, prompts và bộ quy tắc nghiệp vụ.",
    help=doc_help("config_bundle.member"),
)

environ = os.environ
profiles = profiles_manager.load_profiles()

profile_labels = [f"{p.name} ({p.domain})" for p in profiles]
action_labels = profile_labels + ["➕ Đăng ký hồ sơ kênh mới..."]

selected_label = st.selectbox(
    "Chọn kênh giám sát cần quản lý",
    action_labels,
    key="select_channel_profile",
)

if selected_label == "➕ Đăng ký hồ sơ kênh mới...":
    st.subheader("Đăng ký hồ sơ kênh giám sát mới")
    st.text(
        "Khai báo thông số kênh mới để hệ thống theo dõi song song theo kiến trúc plugins đa kênh."
    )

    with st.form("new_channel_profile_form"):
        new_id = st.text_input("Mã định danh kênh (ID, ví dụ: csoc, fraud_alert)")
        new_name = st.text_input("Tên hiển thị (ví dụ: CSOC — Giám sát Cảnh báo Nội bộ)")
        new_domain = st.text_input("Lĩnh vực / Nghiệp vụ (ví dụ: Internal Security Operations)")
        new_desc = st.text_area("Mô tả mục tiêu giám sát")

        col1, col2 = st.columns(2)
        with col1:
            new_source_type = st.selectbox(
                "Loại nguồn tin (Source Adapter)",
                ["telegram", "discord", "rss", "webhook"],
            )
            new_source_channel = st.text_input(
                "Kênh nguồn (Channel handle, ID, URL hoặc ${ENV_VAR})",
                value="@my_channel",
            )
            new_destination = st.text_input(
                "Kênh nhận báo cáo (Destination chat / webhook)",
                value="@my_alert_group",
            )

        with col2:
            new_vendor = st.selectbox(
                "AI Backend (Analyzer Plugin)",
                ["codex", "opencode", "claude", "openai", "ollama"],
            )
            new_model = st.text_input("Tên mô hình AI", value="gpt-5.6-luna")
            tmpl_labels = [f"{p.name} ({p.domain})" for p in profiles]
            template_idx = st.selectbox(
                "Mẫu cấu hình kênh kế thừa",
                list(range(len(tmpl_labels))) if tmpl_labels else [0],
                format_func=lambda i: tmpl_labels[i] if i < len(tmpl_labels) else "Mặc định",
                key="new_profile_template_idx",
            )

        hours = st.text_input("Khung giờ giám sát", value="07:00 - 18:00")
        interval_choice = st.selectbox(
            "Chu kỳ kích hoạt (phút)",
            [5, 10, 15, 30, 60, 120, 360, 720, 1440],
            index=4,
        )

        confirm_create = st.checkbox("Xác nhận tạo mới hồ sơ kênh này")
        submit_create = st.form_submit_button("Lưu và kích hoạt hồ sơ kênh")

    if submit_create:
        if not confirm_create:
            st.warning("Vui lòng xác nhận trước khi lưu.")
        elif not new_id.strip() or not new_name.strip():
            st.error("Rule ID và mô tả không được để trống.")
        elif any(p.id == new_id.strip().lower() for p in profiles):
            st.error("Configuration validation failed.")
        else:
            tmpl_p = profiles[template_idx] if template_idx < len(profiles) else profiles[0]
            new_pid = new_id.strip().lower()

            new_profile_dir = _CONFIG_DIR / "profiles" / new_pid
            new_prompts_dir = new_profile_dir / "prompts"
            new_profile_dir.mkdir(parents=True, exist_ok=True)
            new_prompts_dir.mkdir(parents=True, exist_ok=True)

            new_prod_toml = new_profile_dir / "production.toml"
            if not new_prod_toml.exists():
                new_prod_toml.write_text(
                    'config_version = 2\nincludes = [\n  "../../service.toml",\n  "runtime.toml",\n  "../../components.toml",\n  "../../pipeline.toml",\n  "providers.toml",\n  "rules.toml",\n  "../../resilience.toml",\n  "../../retention.toml",\n  "../../incidents.toml",\n]\n',
                    encoding="utf-8",
                )

            new_runtime_toml = new_profile_dir / "runtime.toml"
            if not new_runtime_toml.exists():
                new_runtime_toml.write_text(
                    f'[runtime]\nstate_directory = "/var/lib/mti-digest/{new_pid}"\nwork_directory = "/var/lib/mti-digest/{new_pid}/work"\nreport_directory = "/var/lib/mti-digest/{new_pid}/reports"\n',
                    encoding="utf-8",
                )

            new_providers_toml = new_profile_dir / "providers.toml"
            if not new_providers_toml.exists():
                new_providers_toml.write_text(
                    f'[providers.telegram]\napi_id = "${{MTI_API_ID}}"\napi_hash = "${{MTI_API_HASH}}"\nsession = "${{MTI_SOURCE_SESSION}}"\nsource_channel = "{new_source_channel.strip()}"\nbot_token = "${{MTI_BOT_TOKEN}}"\ndestination_chat = "{new_destination.strip()}"\n\n[providers.codex]\nbinary = "${{MTI_CODEX_BIN}}"\nmodel = "{new_model.strip()}"\n',
                    encoding="utf-8",
                )

            tmpl_dir = _CONFIG_DIR / "profiles" / tmpl_p.id
            new_rules_toml = new_profile_dir / "rules.toml"
            if not new_rules_toml.exists():
                tmpl_rules = tmpl_dir / "rules.toml"
                if tmpl_rules.exists():
                    new_rules_toml.write_text(
                        tmpl_rules.read_text(encoding="utf-8"), encoding="utf-8"
                    )
                else:
                    new_rules_toml.write_text(
                        '[rules]\n[rules.priorities]\ncritical = 100\nhigh = 80\nmedium = 50\nlow = 20\n[rules.evidence_policy]\nmalware_novelty = "require-source-and-behavior"\n[rules.catalogs]\n[[rules.entries]]\nid = "default-rule"\npriority = "high"\ndescription = "Default rule"\nenabled = true\n',
                        encoding="utf-8",
                    )

            tmpl_ext = tmpl_dir / "prompts" / "extract.md"
            new_ext = new_prompts_dir / "extract.md"
            if not new_ext.exists():
                if tmpl_ext.exists():
                    new_ext.write_text(tmpl_ext.read_text(encoding="utf-8"), encoding="utf-8")
                elif (_PROJECT_ROOT / tmpl_p.extract_prompt).exists():
                    new_ext.write_text(
                        (_PROJECT_ROOT / tmpl_p.extract_prompt).read_text(encoding="utf-8"),
                        encoding="utf-8",
                    )

            tmpl_synth = tmpl_dir / "prompts" / "synthesize.md"
            new_synth = new_prompts_dir / "synthesize.md"
            if not new_synth.exists():
                if tmpl_synth.exists():
                    new_synth.write_text(tmpl_synth.read_text(encoding="utf-8"), encoding="utf-8")
                elif (_PROJECT_ROOT / tmpl_p.synthesize_prompt).exists():
                    new_synth.write_text(
                        (_PROJECT_ROOT / tmpl_p.synthesize_prompt).read_text(encoding="utf-8"),
                        encoding="utf-8",
                    )

            new_profile = ChannelProfile(
                id=new_pid,
                name=new_name.strip(),
                domain=new_domain.strip(),
                description=new_desc.strip(),
                status="Active",
                source_type=new_source_type,
                source_channel=new_source_channel.strip(),
                destination_chat=new_destination.strip(),
                analyzer_vendor=new_vendor,
                analyzer_model=new_model.strip(),
                extract_prompt=f"config/profiles/{new_pid}/prompts/extract.md",
                synthesize_prompt=f"config/profiles/{new_pid}/prompts/synthesize.md",
                ruleset_file=f"profiles/{new_pid}/rules.toml",
                config_file=f"profiles/{new_pid}/production.toml",
                schedule_active_hours=hours.strip(),
                schedule_interval_minutes=int(interval_choice),
            )
            profiles_manager.upsert_profile(new_profile)
            st.success("Configuration change was committed successfully.")
            st.rerun()

    st.stop()


# FIND SELECTED PROFILE
selected_index = profile_labels.index(selected_label)
profile = profiles[selected_index]
metrics = profiles_manager.get_profile_metrics(profile, _PROJECT_ROOT)

# PROFILE BANNER & METRICS
with st.container(border=True):
    col_hdr, col_badge = st.columns([4, 1])
    with col_hdr:
        st.subheader("Thông tin hồ sơ kênh")
        st.write(f"**{profile.name}** (`{profile.id}`)")
        st.write(profile.description)
    with col_badge:
        st.text(f"Trạng thái: {profile.status}")

    st.divider()

    m1, m2, m3, m4 = st.columns(4)
    with m1:
        st.write("**Nguồn tin**")
        st.text(f"{profile.source_type.upper()}")
        st.text(metrics["effective_source_channel"])
    with m2:
        st.write("**Checkpoint**")
        st.text(metrics["checkpoint"])
        st.text(metrics["checkpoint_time"])
    with m3:
        st.write("**AI Backend**")
        st.text(profile.analyzer_vendor)
        st.text(profile.analyzer_model)
    with m4:
        st.write("**Quy tắc giám sát**")
        st.text(f"{metrics['rules_count']} rules ({metrics['enabled_rules']} active)")
        st.text(f"{metrics['critical_rules']} Critical / {metrics['high_rules']} High")

st.divider()

# TABS FOR INDIVIDUAL CHANNEL MANAGEMENT
tab_source, tab_ai, tab_catalogs, tab_rules, tab_schedule, tab_incidents = st.tabs(
    [
        "Nguồn tin & Checkpoint",
        "Mô hình AI & Prompts",
        "Vendors & Thực thể giám sát",
        "Bộ quy tắc nghiệp vụ",
        "Cấu hình & Lập lịch",
        "Nhật ký sự việc",
    ]
)

# TAB 1: NGUỒN TIN & CHECKPOINT
with tab_source:
    st.subheader("Cấu hình Nguồn tin & Vị trí Checkpoint")
    st.write(
        "Mỗi kênh có vị trí checkpoint riêng biệt để đảm bảo không bỏ sót tin nhắn và không quét trùng lặp."
    )

    c1, c2 = st.columns(2)
    with c1:
        st.text(f"Loại nguồn tin (Adapter): {profile.source_type.upper()}")
        st.text(f"Kênh nguồn tin: {metrics['effective_source_channel']}")
        st.text(
            f"Kênh đích nhận cảnh báo: {metrics.get('effective_destination_chat', profile.destination_chat)}"
        )

    with c2:
        st.text(f"Vị trí Checkpoint hiện tại: {metrics['checkpoint']}")
        st.text(f"Thời điểm cập nhật gần nhất: {metrics['checkpoint_time']}")
        st.info(
            "Checkpoint là vị trí message ID cao nhất đã được xử lý và ghi nhận bền vững trong state.json."
        )

    st.divider()
    st.subheader("Thao tác Checkpoint")
    st.write(
        "Khi kênh bị dừng lâu ngày hoặc backlog tin nhắn quá lớn, bạn có thể nhảy cóc checkpoint tới tin mới nhất chưa đọc."
    )

    with st.container(border=True):
        st.write("**Reset Checkpoint tới tin mới nhất**")
        st.text(
            "Thao tác này sẽ lấy ID tin nhắn mới nhất trên kênh và cập nhật checkpoint, bỏ qua tin tồn đọng."
        )
        confirm_reset = st.checkbox(
            f"Tôi xác nhận muốn reset checkpoint cho kênh {profile.name}",
            key=f"confirm_reset_channel_{profile.id}",
        )
        btn_reset = st.button(
            "Thực hiện Reset Checkpoint",
            icon=":material/fast_forward:",
            key=f"btn_reset_channel_{profile.id}",
        )

        if btn_reset:
            if not confirm_reset:
                st.warning("Vui lòng xác nhận trước khi lưu.")
            else:
                with st.spinner("Đang thực hiện reset checkpoint qua privileged runner..."):
                    try:
                        result = operations_lib.execute_registered_operation(
                            _PROJECT_ROOT, "reset-checkpoint", confirmed=True
                        )
                        render_result(result)
                    except Exception as err:
                        st.error("Checkpoint reset failed.")
                        st.text(f"Error detail: {err}")

# TAB 2: AI BACKEND & PROMPTS
with tab_ai:
    st.subheader("Mô hình AI & Hệ thống Prompts")
    st.write(
        "Từng kênh có thể sử dụng các nhà cung cấp AI khác nhau (Codex, OpenCode, Claude...) "
        "và các bộ prompt trích xuất/tổng hợp chuyên biệt cho nghiệp vụ đó."
    )

    st.text(f"AI Vendor: {profile.analyzer_vendor} | Model: {profile.analyzer_model}")

    prompt_choice = st.radio(
        "Chọn Prompt để xem và biên tập",
        [
            f"Prompt Trích xuất (Extract): {profile.extract_prompt}",
            f"Prompt Tổng hợp (Synthesize): {profile.synthesize_prompt}",
        ],
        key=f"prompt_choice_{profile.id}",
    )

    target_prompt_rel = (
        profile.extract_prompt if "Extract" in prompt_choice else profile.synthesize_prompt
    )
    target_prompt_file = _PROJECT_ROOT / target_prompt_rel

    if not target_prompt_file.exists():
        st.warning("Prompt file could not be found.")
    else:
        prompt_content = target_prompt_file.read_text(encoding="utf-8")
        if not is_safe_config_text(prompt_content, environ):
            st.error("Configuration content cannot be displayed.")
        else:
            edited_prompt = st.text_area(
                f"Nội dung Prompt ({target_prompt_file.name})",
                value=prompt_content,
                height=320,
                key=f"prompt_editor_{profile.id}_{target_prompt_file.name}",
            )

            with st.form(f"save_prompt_form_{profile.id}_{target_prompt_file.name}"):
                confirm_save = st.checkbox(
                    f"Xác nhận cập nhật nội dung prompt '{target_prompt_file.name}' cho kênh {profile.name}"
                )
                btn_save = st.form_submit_button("Lưu nội dung prompt")

            if btn_save:
                if not confirm_save:
                    st.warning("Vui lòng xác nhận trước khi lưu.")
                elif not is_safe_config_text(edited_prompt, environ):
                    st.error("Configuration content cannot be displayed.")
                else:
                    try:
                        target_prompt_file.write_text(
                            edited_prompt.strip() + "\n", encoding="utf-8"
                        )
                        st.success("Prompt was updated successfully.")
                    except Exception as err:
                        st.error("Could not save prompt file.")
                        st.text(f"Error detail: {err}")

# LOAD RULESET & CATALOGS FOR SELECTED PROFILE
rule_path = _CONFIG_DIR / profile.ruleset_file
rule_load_error = False
rule_content = ""
rules_doc: dict[str, Any] = {}
rules_list: list[dict[str, Any]] = []
catalogs: dict[str, list[str]] = {}
priorities: list[str] = ["critical", "high", "medium", "low"]

if not rule_path.exists():
    rule_load_error = True
else:
    rule_content = rule_path.read_text(encoding="utf-8")
    if not is_safe_config_text(rule_content, environ):
        rule_load_error = True
    else:
        rules_doc = rules_manager.load_rules_doc(rule_content)
        rules_list = rules_manager.get_rules(rules_doc)
        catalogs = rules_manager.get_catalogs(rules_doc)
        priorities = rules_manager.get_priorities(rules_doc)

# TAB 3: VENDORS & THỰC THỂ GIÁM SÁT
with tab_catalogs:
    st.subheader("Thực thể & Vendors giám sát (Catalogs)")
    st.write(
        f"Mỗi kênh giám sát (**{profile.name}**) sở hữu bộ danh mục Vendors và từ khoá thực thể riêng biệt "
        "được cấu hình để phát hiện và phân loại sự kiện đặc thù cho kênh này."
    )

    if rule_load_error:
        st.error("Could not load security rules.")
    elif not catalogs:
        st.info("No security rules configured.")
    else:
        c1_cat, c2_cat = st.columns(2)
        with c1_cat:
            st.write(f"**Tổng số danh mục:** {len(catalogs)} nhóm thực thể")
        with c2_cat:
            total_kws = sum(len(v) for v in catalogs.values())
            st.write(f"**Tổng số từ khoá / Vendors:** {total_kws} thực thể")

        catalog_keys = list(catalogs.keys())
        cat_labels = [
            f"{_CATALOG_FRIENDLY_NAMES.get(k, k)} ({len(catalogs[k])} mục) — [{k}]"
            for k in catalog_keys
        ]
        selected_cat_label = st.selectbox(
            "Chọn danh mục thực thể cần xem hoặc chỉnh sửa",
            cat_labels,
            key=f"cat_select_{profile.id}",
        )
        selected_cat_key = catalog_keys[cat_labels.index(selected_cat_label)]
        current_items = catalogs[selected_cat_key]

        st.write(f"**Danh mục:** `{selected_cat_key}` ({len(current_items)} từ khoá)")

        filter_kw = st.text_input(
            "Tìm kiếm từ khoá trong danh mục",
            key=f"filter_kw_{profile.id}_{selected_cat_key}",
        )
        matched_items = (
            [it for it in current_items if filter_kw.strip().lower() in it.lower()]
            if filter_kw.strip()
            else current_items
        )

        with st.container(border=True):
            st.write(f"Danh sách từ khoá ({len(matched_items)} / {len(current_items)} mục):")
            if matched_items:
                st.write(" • ".join(f"`{it}`" for it in matched_items))
            else:
                st.text("Không tìm thấy từ khoá phù hợp với bộ lọc.")

        with st.expander("➕ Thêm từ khoá / Vendor mới vào danh mục này"):
            with st.form(f"add_cat_item_form_{profile.id}_{selected_cat_key}"):
                new_item_val = st.text_input(
                    "Tên thực thể / Vendor mới (ví dụ: Palo Alto, Napas, MB App...)",
                    key=f"new_item_input_{profile.id}_{selected_cat_key}",
                )
                confirm_add_item = st.checkbox(
                    "Xác nhận thêm từ khoá này vào danh mục giám sát của kênh",
                    key=f"confirm_add_item_{profile.id}_{selected_cat_key}",
                )
                submit_add_item = st.form_submit_button("Thêm vào danh mục")

            if submit_add_item:
                if not confirm_add_item:
                    st.warning("Vui lòng xác nhận trước khi lưu.")
                elif not new_item_val.strip():
                    st.error("Rule ID và mô tả không được để trống.")
                else:
                    try:
                        updated_doc = rules_manager.add_catalog_item(
                            rules_doc,
                            catalog_name=selected_cat_key,
                            item=new_item_val.strip(),
                        )
                        serialized = rules_manager.serialize_rules(updated_doc)
                        if not is_safe_config_text(serialized, environ):
                            st.error("Configuration content cannot be displayed.")
                        else:
                            checkout_lib.save_config_change(
                                _PROJECT_ROOT,
                                profile.ruleset_file,
                                serialized,
                                environ,
                                entrypoint=profile.config_file,
                            )
                            st.success("Configuration change was committed successfully.")
                            st.rerun()
                    except Exception as err:
                        st.error("Configuration validation failed.")
                        st.text(f"Error detail: {err}")

        with st.expander("📝 Biên tập danh mục hàng loạt (Bulk edit)"):
            bulk_text = "\n".join(current_items)
            edited_bulk = st.text_area(
                "Danh sách từ khoá (mỗi dòng một thực thể / vendor)",
                value=bulk_text,
                height=200,
                key=f"bulk_editor_{profile.id}_{selected_cat_key}",
            )
            with st.form(f"save_bulk_cat_form_{profile.id}_{selected_cat_key}"):
                confirm_bulk = st.checkbox(
                    "Xác nhận cập nhật toàn bộ danh mục từ khoá này",
                    key=f"confirm_bulk_{profile.id}_{selected_cat_key}",
                )
                submit_bulk = st.form_submit_button("Lưu thay đổi danh mục hàng loạt")

            if submit_bulk:
                if not confirm_bulk:
                    st.warning("Vui lòng xác nhận trước khi lưu.")
                else:
                    try:
                        new_items = [
                            line.strip() for line in edited_bulk.splitlines() if line.strip()
                        ]
                        updated_doc = rules_manager.update_catalog(
                            rules_doc,
                            catalog_name=selected_cat_key,
                            items=new_items,
                        )
                        serialized = rules_manager.serialize_rules(updated_doc)
                        if not is_safe_config_text(serialized, environ):
                            st.error("Configuration content cannot be displayed.")
                        else:
                            checkout_lib.save_config_change(
                                _PROJECT_ROOT,
                                profile.ruleset_file,
                                serialized,
                                environ,
                                entrypoint=profile.config_file,
                            )
                            st.success("Configuration change was committed successfully.")
                            st.rerun()
                    except Exception as err:
                        st.error("Configuration validation failed.")
                        st.text(f"Error detail: {err}")

# TAB 4: BỘ QUY TẮC NGHIỆP VỤ
with tab_rules:
    st.subheader("Bộ quy tắc nghiệp vụ")
    st.write(
        f"File quy tắc liên kết: `{profile.ruleset_file}` | "
        f"Tổng số: {metrics['rules_count']} rules ({metrics['enabled_rules']} enabled)"
    )

    if rule_load_error:
        st.error("Could not load security rules.")
    else:
        subtab_list, subtab_add, subtab_edit_delete = st.tabs(
            [
                "Danh sách quy tắc",
                "Thêm quy tắc mới cho kênh này",
                "Chỉnh sửa / Xoá quy tắc",
            ]
        )

        with subtab_list:
            filter_priority = st.selectbox(
                "Lọc theo mức độ ưu tiên",
                ["Tất cả"] + priorities,
                key=f"rules_prio_filter_{profile.id}",
            )
            filtered_rules = [
                r
                for r in rules_list
                if filter_priority == "Tất cả" or r.get("priority") == filter_priority
            ]

            st.write(f"Hiển thị {len(filtered_rules)} / {len(rules_list)} quy tắc:")
            for r in filtered_rules:
                r_id = r.get("id", "")
                r_prio = r.get("priority", "medium")
                r_enabled = r.get("enabled", True)
                r_desc = r.get("description", "")
                r_crit = r.get("criteria", {})

                status_str = "Enabled" if r_enabled else "Disabled"
                with st.expander(f"[{r_prio.upper()}] {r_id} — {status_str}"):
                    st.text(f"Mô tả: {r_desc}")
                    st.text(
                        f"Trạng thái: {'Hoạt động (Enabled)' if r_enabled else 'Đang tắt (Disabled)'}"
                    )
                    if r_crit:
                        st.text("Tiêu chí phát hiện:")
                        for k, v in r_crit.items():
                            if isinstance(v, list):
                                st.text(f"- {k}: {', '.join(str(item) for item in v)}")
                            else:
                                st.text(f"- {k}: {v}")

                    toggle_action_label = (
                        "Tắt quy tắc (Disable)" if r_enabled else "Bật quy tắc (Enable)"
                    )
                    if st.button(toggle_action_label, key=f"quick_toggle_rule_{profile.id}_{r_id}"):
                        try:
                            updated_doc = rules_manager.toggle_rule(rules_doc, r_id, not r_enabled)
                            serialized = rules_manager.serialize_rules(updated_doc)
                            if not is_safe_config_text(serialized, environ):
                                st.error("Configuration content cannot be displayed.")
                            else:
                                checkout_lib.save_config_change(
                                    _PROJECT_ROOT,
                                    profile.ruleset_file,
                                    serialized,
                                    environ,
                                    entrypoint=profile.config_file,
                                )
                                st.success("Configuration change was committed successfully.")
                                st.rerun()
                        except Exception as err:
                            st.error("Configuration validation failed.")
                            st.text(f"Error detail: {err}")

        with subtab_add:
            st.subheader("Thêm quy tắc mới cho kênh")
            st.text(f"Bộ quy tắc mục tiêu: {profile.ruleset_file}")
            with st.form(f"add_rule_form_{profile.id}"):
                new_rule_id = st.text_input("Rule ID (ví dụ: api-latency-critical)")
                new_rule_prio = st.selectbox(
                    "Mức độ ưu tiên", priorities, key=f"add_prio_{profile.id}"
                )
                new_rule_enabled = st.checkbox(
                    "Kích hoạt ngay (Enabled)", value=True, key=f"add_en_{profile.id}"
                )
                new_rule_desc = st.text_area("Mô tả quy tắc", key=f"add_desc_{profile.id}")
                new_rule_impact = st.text_input(
                    "Từ khoá tác động (cách nhau dấu phẩy)", key=f"add_impact_{profile.id}"
                )
                confirm_add_rule = st.checkbox(
                    "Xác nhận lưu quy tắc vào bộ quy tắc của kênh",
                    key=f"confirm_add_{profile.id}",
                )
                submit_add_rule = st.form_submit_button("Lưu quy tắc mới")

            if submit_add_rule:
                if not confirm_add_rule:
                    st.warning("Vui lòng xác nhận trước khi lưu.")
                elif not new_rule_id.strip() or not new_rule_desc.strip():
                    st.error("Rule ID và mô tả không được để trống.")
                else:
                    try:
                        criteria_dict: dict[str, Any] = {}
                        if new_rule_impact.strip():
                            criteria_dict["impact_terms"] = [
                                t.strip() for t in new_rule_impact.split(",") if t.strip()
                            ]
                        updated_doc = rules_manager.add_rule(
                            rules_doc,
                            rule_id=new_rule_id.strip(),
                            priority=new_rule_prio,
                            description=new_rule_desc.strip(),
                            enabled=new_rule_enabled,
                            criteria=criteria_dict,
                        )
                        serialized = rules_manager.serialize_rules(updated_doc)
                        if not is_safe_config_text(serialized, environ):
                            st.error("Configuration content cannot be displayed.")
                        else:
                            checkout_lib.save_config_change(
                                _PROJECT_ROOT,
                                profile.ruleset_file,
                                serialized,
                                environ,
                                entrypoint=profile.config_file,
                            )
                            st.success("Configuration change was committed successfully.")
                            st.rerun()
                    except Exception as err:
                        st.error("Configuration validation failed.")
                        st.text(f"Error detail: {err}")

        with subtab_edit_delete:
            st.subheader("Chỉnh sửa hoặc Xoá quy tắc của kênh")
            rule_ids = [r.get("id", "") for r in rules_list if r.get("id")]
            if not rule_ids:
                st.info("Kênh này chưa có quy tắc nào để chỉnh sửa.")
            else:
                selected_rule_id = st.selectbox(
                    "Chọn quy tắc cần thao tác",
                    rule_ids,
                    key=f"edit_rule_select_{profile.id}",
                )
                target_rule = rules_manager.get_rule_by_id(rules_doc, selected_rule_id) or {}
                target_crit = target_rule.get("criteria", {})

                with st.form(f"edit_rule_form_{profile.id}"):
                    st.write(f"Đang chỉnh sửa quy tắc: **{selected_rule_id}**")
                    curr_prio = target_rule.get("priority", "medium")
                    edit_prio = st.selectbox(
                        "Mức độ ưu tiên (Priority)",
                        priorities,
                        index=priorities.index(curr_prio) if curr_prio in priorities else 0,
                        key=f"edit_prio_{profile.id}",
                    )
                    edit_enabled = st.checkbox(
                        "Trạng thái kích hoạt (Enabled / Disabled)",
                        value=bool(target_rule.get("enabled", True)),
                        key=f"edit_en_{profile.id}",
                    )
                    edit_desc = st.text_area(
                        "Mô tả quy tắc (Description)",
                        value=target_rule.get("description", ""),
                        key=f"edit_desc_{profile.id}",
                    )
                    curr_impact = target_crit.get("impact_terms", [])
                    curr_impact_str = (
                        ", ".join(curr_impact)
                        if isinstance(curr_impact, list)
                        else str(curr_impact)
                    )
                    edit_impact = st.text_input(
                        "Từ khoá tác động (cách nhau dấu phẩy)",
                        value=curr_impact_str,
                        key=f"edit_impact_{profile.id}",
                    )
                    curr_cvss = str(target_crit.get("cvss_min", ""))
                    edit_cvss = st.text_input(
                        "CVSS tối thiểu (tuỳ chọn)",
                        value=curr_cvss,
                        key=f"edit_cvss_{profile.id}",
                    )
                    confirm_edit = st.checkbox(
                        "Xác nhận cập nhật quy tắc này",
                        key=f"confirm_edit_rule_{profile.id}",
                    )
                    submit_edit = st.form_submit_button("Lưu thay đổi quy tắc")

                if submit_edit:
                    if not confirm_edit:
                        st.warning("Vui lòng xác nhận trước khi lưu.")
                    elif not edit_desc.strip():
                        st.error("Rule ID và mô tả không được để trống.")
                    else:
                        try:
                            new_crit = dict(target_crit)
                            if edit_impact.strip():
                                new_crit["impact_terms"] = [
                                    t.strip() for t in edit_impact.split(",") if t.strip()
                                ]
                            elif "impact_terms" in new_crit:
                                del new_crit["impact_terms"]

                            if edit_cvss.strip():
                                try:
                                    new_crit["cvss_min"] = float(edit_cvss.strip())
                                except ValueError:
                                    pass
                            elif "cvss_min" in new_crit:
                                del new_crit["cvss_min"]

                            updated_doc = rules_manager.update_rule(
                                rules_doc,
                                rule_id=selected_rule_id,
                                priority=edit_prio,
                                description=edit_desc.strip(),
                                enabled=edit_enabled,
                                criteria=new_crit,
                            )
                            serialized = rules_manager.serialize_rules(updated_doc)
                            if not is_safe_config_text(serialized, environ):
                                st.error("Configuration content cannot be displayed.")
                            else:
                                checkout_lib.save_config_change(
                                    _PROJECT_ROOT,
                                    profile.ruleset_file,
                                    serialized,
                                    environ,
                                    entrypoint=profile.config_file,
                                )
                                st.success("Configuration change was committed successfully.")
                                st.rerun()
                        except Exception as err:
                            st.error("Configuration validation failed.")
                            st.text(f"Error detail: {err}")

                st.divider()
                st.write("**Xoá quy tắc**")
                st.text(
                    f"Hành động này sẽ xoá hoàn toàn quy tắc {selected_rule_id} khỏi bộ quy tắc của kênh."
                )
                with st.form(f"delete_rule_form_{profile.id}"):
                    confirm_delete = st.checkbox(
                        f"Tôi xác nhận muốn xoá vĩnh viễn quy tắc {selected_rule_id}",
                        key=f"confirm_delete_rule_{profile.id}",
                    )
                    submit_delete = st.form_submit_button("Xoá quy tắc này")

                if submit_delete:
                    if not confirm_delete:
                        st.warning("Vui lòng xác nhận trước khi lưu.")
                    else:
                        try:
                            updated_doc = rules_manager.delete_rule(rules_doc, selected_rule_id)
                            serialized = rules_manager.serialize_rules(updated_doc)
                            if not is_safe_config_text(serialized, environ):
                                st.error("Configuration content cannot be displayed.")
                            else:
                                checkout_lib.save_config_change(
                                    _PROJECT_ROOT,
                                    profile.ruleset_file,
                                    serialized,
                                    environ,
                                    entrypoint=profile.config_file,
                                )
                                st.success("Configuration change was committed successfully.")
                                st.rerun()
                        except Exception as err:
                            st.error("Configuration validation failed.")
                            st.text(f"Error detail: {err}")

# TAB 4: CẤU HÌNH & LẬP LỊCH
with tab_schedule:
    st.subheader("Cấu hình Chạy & Lập lịch Kênh")
    st.write("Khai báo thông số lập lịch và luồng hoạt động tự động của kênh.")

    with st.form(f"edit_profile_schedule_{profile.id}"):
        edit_name = st.text_input("Tên hiển thị kênh", value=profile.name)
        edit_domain = st.text_input("Lĩnh vực / Nghiệp vụ", value=profile.domain)
        edit_desc = st.text_area("Mô tả chi tiết", value=profile.description)
        edit_status = st.selectbox(
            "Trạng thái kênh",
            ["Active", "Standby", "Disabled"],
            index=["Active", "Standby", "Disabled"].index(profile.status)
            if profile.status in ["Active", "Standby", "Disabled"]
            else 0,
        )
        c1, c2 = st.columns(2)
        with c1:
            edit_hours = st.text_input("Khung giờ giám sát", value=profile.schedule_active_hours)
            edit_interval_choice = st.selectbox(
                "Chu kỳ kích hoạt (phút)",
                [5, 10, 15, 30, 60, 120, 360, 720, 1440],
                index=[5, 10, 15, 30, 60, 120, 360, 720, 1440].index(
                    profile.schedule_interval_minutes
                )
                if profile.schedule_interval_minutes in [5, 10, 15, 30, 60, 120, 360, 720, 1440]
                else 4,
            )
        with c2:
            resolved_source = metrics.get("effective_source_channel") or profile.source_channel
            resolved_dest = metrics.get("effective_destination_chat") or profile.destination_chat
            edit_source_chan = st.text_input("Kênh nguồn", value=resolved_source)
            edit_dest_chat = st.text_input("Kênh nhận cảnh báo", value=resolved_dest)

        confirm_save_profile = st.checkbox("Xác nhận cập nhật thông tin hồ sơ kênh này")
        submit_save_profile = st.form_submit_button("Lưu thông tin hồ sơ kênh")

    if submit_save_profile:
        if not confirm_save_profile:
            st.warning("Vui lòng xác nhận trước khi lưu.")
        else:
            updated_profile = ChannelProfile(
                id=profile.id,
                name=edit_name.strip(),
                domain=edit_domain.strip(),
                description=edit_desc.strip(),
                status=edit_status,
                source_type=profile.source_type,
                source_channel=edit_source_chan.strip(),
                destination_chat=edit_dest_chat.strip(),
                analyzer_vendor=profile.analyzer_vendor,
                analyzer_model=profile.analyzer_model,
                extract_prompt=profile.extract_prompt,
                synthesize_prompt=profile.synthesize_prompt,
                ruleset_file=profile.ruleset_file,
                config_file=profile.config_file,
                schedule_active_hours=edit_hours.strip(),
                schedule_interval_minutes=int(edit_interval_choice),
            )

            profiles_manager.upsert_profile(updated_profile)
            st.success("Configuration change was committed successfully.")
            st.rerun()

    st.divider()
    st.subheader("Vận hành Thủ công Kênh (Batch Run & Dry Run)")
    st.write(
        f"Kích hoạt pipeline xử lý tin nhắn trực tiếp cho kênh '{profile.name}' (File cấu hình: {profile.config_file})."
    )

    with st.container(border=True):
        st.write("**1. Chạy Thử Nghiệm Kênh (Dry Run)**")
        st.text(
            "Đọc và phân tích các tin nhắn mới trên kênh nguồn mà không thay đổi checkpoint và không gửi tin Telegram."
        )
        btn_dry_run = st.button(
            "Chạy Thử Nghiệm Kênh (Dry Run)",
            icon=":material/visibility:",
            key=f"btn_dry_run_chan_{profile.id}",
        )
        if btn_dry_run:
            with st.spinner("Đang chạy thử nghiệm pipeline cho kênh..."):
                try:
                    target_cfg = f"config/{profile.config_file}"
                    res = run_cli(["run", "--config", target_cfg, "--dry-run"])
                    render_result(res)
                except Exception as err:
                    st.error("Batch run failed.")
                    st.text(f"Error detail: {err}")

    with st.container(border=True):
        st.write("**2. Kích Hoạt Batch Run (Chạy thật)**")
        st.text(
            "Đọc tin nhắn mới, phân tích trích xuất & tổng hợp sự việc, ghi nhận checkpoint và gửi báo cáo về kênh đích."
        )
        confirm_batch = st.checkbox(
            f"Tôi xác nhận muốn kích hoạt Batch Run thực tế cho kênh {profile.name}",
            key=f"confirm_batch_chan_{profile.id}",
        )
        btn_batch = st.button(
            "Kích Hoạt Batch Run Kênh",
            icon=":material/play_arrow:",
            key=f"btn_batch_chan_{profile.id}",
        )
        if btn_batch:
            if not confirm_batch:
                st.warning("Vui lòng xác nhận trước khi lưu.")
            else:
                with st.spinner("Đang thực hiện batch run cho kênh..."):
                    try:
                        target_cfg = f"config/{profile.config_file}"
                        res = run_cli(["run", "--config", target_cfg])
                        render_result(res)
                    except Exception as err:
                        st.error("Batch run failed.")
                        st.text(f"Error detail: {err}")

# TAB 5: NHẬT KÝ SỰ VIỆC
with tab_incidents:
    st.subheader("Nhật ký sự việc")
    st.write(
        f"Theo dõi các sự việc thực tế được AI phát hiện từ kênh '{profile.name}', kèm liên kết nguồn tin gốc."
    )

    cards = incident_feed.load_incident_cards(
        source_channel=metrics["effective_source_channel"],
        profile_id=profile.id,
    )
    if not cards:
        st.info("No incidents recorded in the operational database.")
    else:
        st.write(f"Tìm thấy {len(cards)} sự việc gần nhất:")
        for card in cards[:10]:
            with st.container(border=True):
                st.write(f"**[{card.severity.upper()}] {card.incident_id}** — {card.event_type}")
                st.text(f"Phát hiện lúc: {card.first_seen_at} | Lần cuối: {card.last_seen_at}")
                if card.summary:
                    st.text(f"Tóm tắt: {card.summary}")
                if profile.is_service_domain:
                    if card.affected_products:
                        st.text(f"Dịch vụ / Sản phẩm: {', '.join(card.affected_products)}")
                    if card.targets:
                        st.text(f"Hiện tượng / Lỗi: {', '.join(card.targets)}")
                else:
                    if card.threat_actor:
                        st.text(f"Đối tượng tình nghi: {card.threat_actor}")
                    if card.cves:
                        st.text(f"CVEs: {', '.join(card.cves)}")
                    if card.targets:
                        st.text(f"Mục tiêu: {', '.join(card.targets)}")
                if card.source_url:
                    st.text(f"Link nguồn: {card.source_url}")
                elif card.source_message_id:
                    st.text(f"Message ID nguồn: #{card.source_message_id}")
