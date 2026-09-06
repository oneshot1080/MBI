"""Streamlit UI page for generating vulnerability and malware alert reports."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

import streamlit as st

from ui._lib.profiles_manager import load_profiles
from ui._lib.report_generator.ai_adapters import (
    CodexCliDraftingAdapter,
    LocalRuleDraftingAdapter,
    ReportDraftingPort,
)
from ui._lib.report_generator.contracts import (
    CveItem,
    MalwareReportData,
    ReportType,
    Severity,
    VulnerabilityReportData,
)
from ui._lib.report_generator.docx_renderer import (
    render_malware_report,
    render_vulnerability_report,
    sanitize_filename,
)
from ui._lib.report_generator.iocs_processor import defang
from ui._lib.report_generator.sentence_builder import (
    build_vulnerability_qualifier_sentence,
)
from ui._lib.report_generator.session_state import get_state, set_state
from ui._lib.report_generator.web_scraper import scrape_article

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_TEMPLATES_DIR = _PROJECT_ROOT / "templates" / "reports"


def _get_output_dir(profile_id: str = "mti") -> Path:
    base = (
        Path(f"/var/lib/mti-digest/{profile_id}/reports/generated")
        if profile_id != "mti"
        else Path("/var/lib/mti-digest/reports/generated")
    )
    try:
        base.mkdir(parents=True, exist_ok=True)
        return base
    except Exception:
        fallback = _PROJECT_ROOT / "reports" / profile_id / "generated"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def _get_drafting_adapter(engine_choice: str) -> ReportDraftingPort:
    if "Codex" in engine_choice:
        return CodexCliDraftingAdapter()
    return LocalRuleDraftingAdapter()


st.header("Generate Report")
st.caption("Tạo báo cáo cảnh báo An ninh mạng theo mẫu chuẩn quy cách của TT.ATTT.")

# Initialize dynamic state via helper
if get_state("gen_stage") is None:
    set_state("gen_stage", "input")
if get_state("gen_report_type") is None:
    set_state("gen_report_type", ReportType.VULNERABILITY)

current_stage = get_state("gen_stage", "input")
current_report_type = get_state("gen_report_type", ReportType.VULNERABILITY)

# ==============================================================================
# STAGE 1: INPUT & DETERMINISTIC CONFIGURATION
# ==============================================================================
if current_stage == "input":
    st.subheader("1. Thiết lập Thông số & Đầu vào")

    profiles = load_profiles()
    profile_map = {p.id: p for p in profiles}
    profile_keys = list(profile_map.keys())

    # 1. Profile & Report Type Selector
    prof_col, type_col = st.columns(2)
    with prof_col:
        chosen_profile_id = st.selectbox(
            "Chọn Channel Profile:",
            options=profile_keys,
            format_func=lambda pid: f"{profile_map[pid].name} ({pid.upper()})"
            if pid in profile_map
            else pid,
            key="gen_report_profile",
        )
        set_state("gen_profile_id", chosen_profile_id)
    with type_col:
        chosen_type_str = st.radio(
            "Chọn loại báo cáo cảnh báo:",
            [
                "🔴 Báo cáo Lỗ hổng bảo mật (Vulnerability Alert)",
                "🟣 Báo cáo Mã độc & Chiến dịch tấn công (Malware Alert)",
            ],
            index=0 if current_report_type == ReportType.VULNERABILITY else 1,
            key="input_report_type_selector",
        )
    is_vuln = "Lỗ hổng" in chosen_type_str
    new_report_type = ReportType.VULNERABILITY if is_vuln else ReportType.MALWARE
    set_state("gen_report_type", new_report_type)

    # 2. Deterministic Parameters Card
    with st.container(border=True):
        st.write("##### ⚙️ Các thông số xác định (Deterministic Parameters)")
        c1, c2, c3 = st.columns(3)
        today_code = datetime.now().strftime("%d%m%Y01")
        prefix = chosen_profile_id.upper() if chosen_profile_id else "MBI"

        with c1:
            report_num = st.text_input(
                "Số hiệu báo cáo (Report ID)",
                value=f"{prefix}-{today_code}",
                help=f"Định dạng chuẩn [{prefix}-DDMMYYYYXX]",
            )
        with c2:
            severity_choice = st.selectbox(
                "Mức độ nghiêm trọng",
                [
                    Severity.CRITICAL.value,
                    Severity.HIGH.value,
                    Severity.MEDIUM.value,
                    Severity.LOW.value,
                ],
                index=0,
                help="Mức độ nghiêm trọng đưa vào tóm tắt đánh giá",
            )
        with c3:
            engine_choice = st.selectbox(
                "AI Drafting Engine",
                ["Codex CLI (Local / MBI_CODEX_BIN)", "Trích xuất Cục bộ (Regex & Heuristics)"],
                index=0,
            )

        # Qualifiers / Checkboxes for Vulnerability
        if is_vuln:
            st.divider()
            st.write("**Câu trạng thái định tính (Qualifiers):**")
            q_c1, q_c2 = st.columns(2)
            with q_c1:
                chk_exploited = st.checkbox(
                    "Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc",
                    value=True,
                    key="chk_v_exploited",
                )
                chk_poc = st.checkbox(
                    "Lỗ hổng đã có mã khai thác (PoC) được công bố trên không gian mạng",
                    value=True,
                    key="chk_v_poc",
                )
            with q_c2:
                chk_no_patch = st.checkbox(
                    "Lỗ hổng hiện chưa có bản vá chính thức từ nhà phát hành",
                    value=False,
                    key="chk_v_no_patch",
                )
                chk_analysis = st.checkbox(
                    "Lỗ hổng đã có bài phân tích kỹ thuật chi tiết công bố trên không gian mạng",
                    value=False,
                    key="chk_v_analysis",
                )

            assembled_sentence = build_vulnerability_qualifier_sentence(
                actively_exploited=chk_exploited,
                has_poc=chk_poc,
                no_patch=chk_no_patch,
                has_analysis=chk_analysis,
            )
            qualifier_input = st.text_input(
                "💬 Câu ghép nối trạng thái (tự động ghép, cho phép chỉnh sửa trực tiếp):",
                value=assembled_sentence,
                key="input_assembled_qualifier",
            )
        else:
            st.divider()
            st.write("**Thông số đặc thù cho Mã độc:**")
            m_c1, m_c2 = st.columns(2)
            with m_c1:
                malware_sentence_input = st.text_input(
                    "Hành vi cốt lõi mặc định:",
                    value=(
                        "Sau khi xâm nhập vào hệ thống nạn nhân, mã độc thu thập "
                        "thông tin nhạy cảm và thực hiện nhiều hành động độc hại khác."
                    ),
                )
            with m_c2:
                region_input = st.text_input(
                    "Khu vực mục tiêu:",
                    value="Toàn cầu",
                )

    # 3. Input Article Source Card
    with st.container(border=True):
        st.write("##### 📥 Dữ liệu bài viết kỹ thuật (Technical Source)")
        source_mode = st.radio(
            "Hình thức cung cấp dữ liệu:",
            ["URL bài viết / Advisory (Tự động cào)", "Dán văn bản phân tích thô"],
            horizontal=True,
        )

        article_url = ""
        raw_text_input = ""
        if "URL" in source_mode:
            article_url = st.text_input(
                "Đường dẫn URL bài viết:",
                placeholder="https://security.example.com/research/vulnerability-writeup",
            )
        else:
            raw_text_input = st.text_area(
                "Nội dung văn bản kỹ thuật:",
                height=220,
                placeholder="Dán toàn bộ nội dung phân tích kỹ thuật, PoC writeup hoặc advisory vào đây...",
            )

    # 4. Draft Action Button
    if st.button(
        "✨ Phân tích & Soạn thảo bản thảo (AI Draft)",
        type="primary",
        icon=":material/auto_awesome:",
        use_container_width=True,
    ):
        target_input = article_url if "URL" in source_mode else raw_text_input
        if not target_input.strip():
            st.error("Vui lòng nhập URL hoặc dán nội dung văn bản trước khi tiếp tục.")
            st.stop()

        with st.spinner("Đang trích xuất dữ liệu bài viết và soạn thảo bản thảo qua AI..."):
            article = scrape_article(
                target_input,
                is_url=("URL" in source_mode),
            )
            set_state("gen_article", article)

            clean_date_str = (
                report_num.split("-", 1)[-1].strip() if "-" in report_num else report_num.strip()
            )
            report_prefix = (
                report_num.split("-", 1)[0].strip()
                if "-" in report_num
                else (chosen_profile_id.upper() if chosen_profile_id else "MBI")
            )
            sev_enum = Severity(severity_choice)
            adapter = _get_drafting_adapter(engine_choice)

            if is_vuln:
                vuln_draft = asyncio.run(
                    adapter.draft_vulnerability(
                        article,
                        severity=sev_enum,
                        qualifier_sentence=qualifier_input,
                        date_str=clean_date_str,
                        report_prefix=report_prefix,
                    )
                )
                vuln_draft.report_id = report_num
                set_state("gen_vuln_data", vuln_draft)
            else:
                mal_draft = asyncio.run(
                    adapter.draft_malware(
                        article,
                        severity=sev_enum,
                        date_str=clean_date_str,
                        report_prefix=report_prefix,
                    )
                )
                mal_draft.report_id = report_num
                mal_draft.default_malware_sentence = malware_sentence_input
                mal_draft.region = region_input
                set_state("gen_malware_data", mal_draft)

            set_state("gen_rendered_bytes", None)
            set_state("gen_stage", "preview")
            st.rerun()


# ==============================================================================
# STAGE 2: PREVIEW & EDITORIAL WORKSPACE
# ==============================================================================
elif current_stage == "preview":
    st.subheader("2. Xem trước & Hiệu chỉnh Bản thảo (Editorial Workspace)")
    st.caption("Bản thảo đã được tổng hợp. Bạn có toàn quyền sửa đổi mọi trường dữ liệu.")

    if st.button("⬅️ Quay lại thiết lập ban đầu", icon=":material/arrow_back:"):
        set_state("gen_stage", "input")
        st.rerun()

    article = get_state("gen_article")
    available_images = article.images if article else []

    # --------------------------------------------------------------------------
    # EDITORIAL FOR VULNERABILITY REPORT
    # --------------------------------------------------------------------------
    if current_report_type == ReportType.VULNERABILITY:
        v_data: VulnerabilityReportData = get_state("gen_vuln_data")
        tab_meta, tab_cves, tab_recs = st.tabs(
            [
                "📄 Thông tin cảnh báo",
                "🔬 Chi tiết các CVE (Đa CVE)",
                "🛡️ Điều kiện & Khuyến cáo",
            ]
        )

        with tab_meta:
            v_data.report_id = st.text_input(
                "Số hiệu báo cáo:", value=v_data.report_id, key="v_edit_id"
            )
            v_data.date_str = (
                v_data.report_id.split("-", 1)[-1].strip()
                if "-" in v_data.report_id
                else v_data.report_id.strip()
            )
            v_data.title = st.text_input(
                "Tiêu đề cảnh báo (sau cụm 'Cảnh báo về '):",
                value=v_data.title,
                key="v_edit_title",
            )
            v_data.products = st.text_input(
                "Sản phẩm bị ảnh hưởng:", value=v_data.products, key="v_edit_prod"
            )
            v_data.summary = st.text_area(
                "Đoạn mở đầu (Summary):", value=v_data.summary, height=90, key="v_edit_sum"
            )
            v_data.qualifier_sentence = st.text_area(
                "Câu trạng thái định tính (Qualifiers):",
                value=v_data.qualifier_sentence,
                height=70,
                key="v_edit_qual",
            )

        with tab_cves:
            st.write("**Danh sách các lỗ hổng (CVEs):**")
            for idx, cve in enumerate(v_data.cve_list):
                with st.expander(f"Mục #{idx + 1}: {cve.cve_id} — {cve.name}", expanded=(idx == 0)):
                    c_col1, c_col2, c_col3 = st.columns([2, 3, 1])
                    with c_col1:
                        cve.cve_id = st.text_input(
                            f"Mã CVE #{idx + 1}", value=cve.cve_id, key=f"cve_id_{idx}"
                        )
                    with c_col2:
                        cve.name = st.text_input(
                            f"Tên loại lỗ hổng #{idx + 1}",
                            value=cve.name,
                            key=f"cve_name_{idx}",
                        )
                    with c_col3:
                        cve.cvss = st.text_input(
                            f"CVSS #{idx + 1}", value=cve.cvss, key=f"cve_cvss_{idx}"
                        )

                    cve_details_text = "\n\n".join(cve.detail_paragraphs)
                    cve_details_edit = st.text_area(
                        f"Chi tiết kỹ thuật CVE #{idx + 1} (mỗi đoạn cách nhau một dòng trống):",
                        value=cve_details_text,
                        height=150,
                        key=f"cve_detail_{idx}",
                    )
                    cve.detail_paragraphs = [
                        p.strip() for p in cve_details_edit.split("\n\n") if p.strip()
                    ]

                    cve_attack_text = "\n".join(cve.attack_scenarios)
                    cve_attack_edit = st.text_area(
                        f"Kịch bản tấn công CVE #{idx + 1} (mỗi bước một dòng):",
                        value=cve_attack_text,
                        height=100,
                        key=f"cve_atk_{idx}",
                    )
                    cve.attack_scenarios = [
                        s.strip() for s in cve_attack_edit.split("\n") if s.strip()
                    ]

            if st.button("➕ Thêm một CVE mới vào báo cáo", icon=":material/add:"):
                v_data.cve_list.append(
                    CveItem(
                        cve_id="CVE-2026-XXXX",
                        name="lỗ hổng mới",
                        product=v_data.products,
                        cvss="9.0",
                        detail_paragraphs=["Mô tả phân tích kỹ thuật của lỗ hổng."],
                        attack_scenarios=["Bước 1: Khai thác."],
                    )
                )
                st.rerun()

        with tab_recs:
            conds_text = "\n".join(v_data.conditions_list)
            conds_edit = st.text_area(
                "Điều kiện khai thác (mỗi điều kiện một dòng):",
                value=conds_text,
                height=110,
            )
            v_data.conditions_list = [c.strip() for c in conds_edit.split("\n") if c.strip()]

            vers_text = "\n".join(v_data.versions_list)
            vers_edit = st.text_area(
                "Phiên bản bị ảnh hưởng (mỗi phiên bản một dòng):",
                value=vers_text,
                height=110,
            )
            v_data.versions_list = [v.strip() for v in vers_edit.split("\n") if v.strip()]

            recs_text = "\n".join(v_data.recommendations_list)
            recs_edit = st.text_area(
                "Khuyến cáo thực hiện (mỗi khuyến cáo một dòng):",
                value=recs_text,
                height=110,
            )
            v_data.recommendations_list = [r.strip() for r in recs_edit.split("\n") if r.strip()]

            refs_text = "\n".join(v_data.reference_urls)
            refs_edit = st.text_area(
                "Link tham khảo nguồn (mỗi URL một dòng):",
                value=refs_text,
                height=90,
            )
            v_data.reference_urls = [u.strip() for u in refs_edit.split("\n") if u.strip()]

        st.divider()

        # Render Button for Vulnerability
        filename_preview = (
            f"[{v_data.report_id}] Cảnh báo về {sanitize_filename(v_data.title)}.docx"
        )
        st.write(f"**Tên file kết xuất dự kiến:** `{filename_preview}`")

        c_render, _ = st.columns([2, 3])
        with c_render:
            if st.button(
                "📄 Kết xuất File Báo cáo Word (.docx)",
                type="primary",
                icon=":material/save:",
                use_container_width=True,
            ):
                tmpl_file = _TEMPLATES_DIR / "flaw_template.docx"
                out_dir = _get_output_dir(get_state("gen_profile_id", "mti"))
                out_file = out_dir / filename_preview
                with st.spinner("Đang kết xuất báo cáo Word qua template..."):
                    render_vulnerability_report(v_data, tmpl_file, out_file)
                    set_state("gen_rendered_bytes", out_file.read_bytes())
                    set_state("gen_rendered_filename", filename_preview)
                    st.success("Báo cáo Word đã được kết xuất thành công.")
                    st.text(f"Bản sao đã lưu tại: {out_file}")

    # --------------------------------------------------------------------------
    # EDITORIAL FOR MALWARE REPORT
    # --------------------------------------------------------------------------
    else:
        m_data: MalwareReportData = get_state("gen_malware_data")
        tab_meta, tab_analysis, tab_iocs = st.tabs(
            [
                "📄 Thông tin cảnh báo",
                "🔬 Phân tích kỹ thuật & Gắn ảnh",
                "🏷️ Dấu hiệu nhận biết & IOCs",
            ]
        )

        with tab_meta:
            m_data.report_id = st.text_input(
                "Số hiệu báo cáo:", value=m_data.report_id, key="m_edit_id"
            )
            m_data.date_str = (
                m_data.report_id.split("-", 1)[-1].strip()
                if "-" in m_data.report_id
                else m_data.report_id.strip()
            )
            m_data.name = st.text_input(
                "Tên chiến dịch / Mã độc (sau cụm 'Cảnh báo về '):",
                value=m_data.name,
                key="m_edit_name",
            )
            m_data.summary = st.text_area(
                "Tóm tắt mục tiêu & hành vi:",
                value=m_data.summary,
                height=80,
                key="m_edit_sum",
            )
            m_data.default_malware_sentence = st.text_input(
                "Câu hành vi mặc định của TT.ATTT:",
                value=m_data.default_malware_sentence,
                key="m_edit_def_sent",
            )
            m_data.region = st.text_input(
                "Khu vực mục tiêu:", value=m_data.region, key="m_edit_reg"
            )
            m_data.recommendations = st.text_area(
                "Khuyến cáo đặc thù cho chiến dịch:",
                value=m_data.recommendations,
                height=80,
                key="m_edit_rec",
            )

        with tab_analysis:
            st.write("**Các đoạn văn phân tích chi tiết & Gắn ảnh minh hoạ theo ngữ cảnh:**")
            image_options = ["(Không chèn ảnh)"] + [
                f"Ảnh #{idx + 1}: {img.alt_text[:50]}" for idx, img in enumerate(available_images)
            ]

            for idx, para in enumerate(m_data.analysis_paragraphs):
                with st.container(border=True):
                    st.write(f"**Đoạn văn phân tích #{idx + 1}:**")
                    para_edit = st.text_area(
                        f"Nội dung đoạn #{idx + 1}",
                        value=para,
                        height=110,
                        key=f"m_para_{idx}",
                    )
                    m_data.analysis_paragraphs[idx] = para_edit

                    if available_images:
                        selected_img_opt = st.selectbox(
                            f"🖼️ Chọn ảnh minh hoạ chèn SAU đoạn #{idx + 1}:",
                            image_options,
                            key=f"m_img_sel_{idx}",
                        )
                        if selected_img_opt != "(Không chèn ảnh)":
                            img_idx = image_options.index(selected_img_opt) - 1
                            chosen_img = available_images[img_idx]
                            m_data.image_assignments[idx] = chosen_img.local_path
                            st.image(
                                chosen_img.local_path,
                                caption=f"Xem trước ảnh chèn sau đoạn #{idx + 1}",
                                width=350,
                            )
                        elif idx in m_data.image_assignments:
                            del m_data.image_assignments[idx]

            if st.button("➕ Thêm đoạn văn phân tích mới", icon=":material/add:"):
                m_data.analysis_paragraphs.append(
                    "Bổ sung đoạn văn phân tích kỹ thuật tiếp theo..."
                )
                st.rerun()

        with tab_iocs:
            st.write("**Chỉ số kỹ thuật & Hạ tầng độc hại (IOCs):**")
            ioc_c1, ioc_c2 = st.columns(2)
            with ioc_c1:
                md5_text = "\n".join(m_data.md5_list)
                md5_edit = st.text_area("Mã MD5 (mỗi dòng một mã):", value=md5_text, height=100)
                m_data.md5_list = [x.strip() for x in md5_edit.split("\n") if x.strip()]

                sha1_text = "\n".join(m_data.sha1_list)
                sha1_edit = st.text_area("Mã SHA1 (mỗi dòng một mã):", value=sha1_text, height=100)
                m_data.sha1_list = [x.strip() for x in sha1_edit.split("\n") if x.strip()]

                sha256_text = "\n".join(m_data.sha256_list)
                sha256_edit = st.text_area(
                    "Mã SHA256 (mỗi dòng một mã):", value=sha256_text, height=100
                )
                m_data.sha256_list = [x.strip() for x in sha256_edit.split("\n") if x.strip()]

            with ioc_c2:
                dom_text = "\n".join(m_data.domains_list)
                dom_edit = st.text_area("Domains (tự động defang [.]):", value=dom_text, height=150)
                m_data.domains_list = [defang(x.strip()) for x in dom_edit.split("\n") if x.strip()]

                ips_text = "\n".join(m_data.ips_list)
                ips_edit = st.text_area("IPs (tự động defang [.]):", value=ips_text, height=150)
                m_data.ips_list = [defang(x.strip()) for x in ips_edit.split("\n") if x.strip()]

        st.divider()

        # Render Button for Malware
        filename_preview = f"[{m_data.report_id}] Cảnh báo về {sanitize_filename(m_data.name)}.docx"
        st.write(f"**Tên file kết xuất dự kiến:** `{filename_preview}`")

        c_render, _ = st.columns([2, 3])
        with c_render:
            if st.button(
                "📄 Kết xuất File Báo cáo Word (.docx)",
                type="primary",
                icon=":material/save:",
                use_container_width=True,
            ):
                tmpl_file = _TEMPLATES_DIR / "malware_template.docx"
                out_dir = _get_output_dir(get_state("gen_profile_id", "mti"))
                out_file = out_dir / filename_preview
                with st.spinner("Đang kết xuất báo cáo Word qua template..."):
                    render_malware_report(m_data, tmpl_file, out_file)
                    set_state("gen_rendered_bytes", out_file.read_bytes())
                    set_state("gen_rendered_filename", filename_preview)
                    st.success("Báo cáo Word đã được kết xuất thành công.")
                    st.text(f"Bản sao đã lưu tại: {out_file}")

    # --------------------------------------------------------------------------
    # DOWNLOAD ACTION (WHEN FILE IS RENDERED)
    # --------------------------------------------------------------------------
    rendered_bytes = get_state("gen_rendered_bytes")
    rendered_filename = get_state("gen_rendered_filename")
    if rendered_bytes is not None and rendered_filename is not None:
        st.divider()
        st.subheader("3. Tải Báo cáo Về Máy Tính")
        st.download_button(
            label="⬇️ Tải file báo cáo về máy tính (.docx)",
            data=rendered_bytes,
            file_name=rendered_filename,
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            type="primary",
            icon=":material/download:",
        )
