"""Reports and manifests page: browse, render, and download permitted artifacts safely."""

from __future__ import annotations

import streamlit as st

from ui._lib.docs import doc_help
from ui._lib.profiles_manager import load_profiles
from ui._lib.reports_manager import load_report_files, load_run_records, read_redacted_report

st.header("Reports and manifests")
st.caption(
    "Stored reports and manifests are rendered only in redacted form.",
    help=doc_help("reports.browse"),
)

# 0. Profile Selector
profiles = load_profiles()
profile_map = {p.id: p for p in profiles}
profile_keys = list(profile_map.keys())
selected_profile_id = st.radio(
    "Chọn Channel Profile:",
    options=profile_keys,
    format_func=lambda pid: f"{profile_map[pid].name} ({pid.upper()})"
    if pid in profile_map
    else pid,
    horizontal=True,
    key="reports_profile_selector",
)

tab_manifests, tab_reports = st.tabs(
    [
        "📋 Hồ sơ phiên chạy (Run Manifests)",
        "📄 Kho báo cáo (Stored Reports)",
    ]
)

# Tab 1: Run Manifests
with tab_manifests:
    runs = load_run_records(profile_id=selected_profile_id, limit=50)
    if not runs:
        st.info("Chưa có hồ sơ phiên chạy nào được ghi nhận cho profile này.")
    else:
        m1, m2, m3 = st.columns(3)
        with m1:
            st.text(f"Tổng phiên chạy: {len(runs)}")
        with m2:
            st.text(f"Phiên mới nhất: {runs[0].run_id}")
        with m3:
            st.text(f"Trạng thái: {runs[0].status.upper()}")

        table_rows = [
            {
                "Thời gian bắt đầu": r.started_at,
                "Run ID": r.run_id,
                "Trạng thái": r.status,
                "Số tin quét": r.message_count,
                "Dải tin nhắn": r.message_range,
                "Telegram Delivery": r.delivery_receipt,
                "Rules Hash": r.rules_hash,
            }
            for r in runs
        ]
        st.dataframe(table_rows, use_container_width=True)

        st.subheader("Chi tiết Run Manifest")
        for chosen_run in runs[:15]:
            run_title = (
                f"[{chosen_run.status.upper()}] {chosen_run.run_id} — {chosen_run.started_at}"
            )
            with st.expander(run_title):
                st.text(f"Run ID: {chosen_run.run_id} | Trạng thái: {chosen_run.status}")
                st.text(
                    f"Thời gian bắt đầu: {chosen_run.started_at} | Hoàn tất: {chosen_run.completed_at}"
                )
                st.text(
                    f"Số tin nhắn quét: {chosen_run.message_count} (Dải tin: {chosen_run.message_range})"
                )
                st.text(f"Giao nhận Telegram: {chosen_run.delivery_receipt}")
                if chosen_run.artifact_id:
                    st.text(f"Artifact ID / File: {chosen_run.artifact_id}")
                if chosen_run.error_category:
                    st.error("Phiên chạy ghi nhận lỗi kỹ thuật hoặc gián đoạn.")
                    st.text(
                        f"Chi tiết lỗi: [{chosen_run.error_category}] {chosen_run.error_detail}"
                    )
                st.json(chosen_run.raw_payload)

# Tab 2: Stored Reports
with tab_reports:
    report_files = load_report_files(profile_id=selected_profile_id, limit=50)
    if not report_files:
        st.info("Chưa có bản báo cáo markdown nào được lưu trữ cho profile này.")
    else:
        st.caption(
            "Danh sách các bản báo cáo Markdown đã kết xuất và lưu trữ an toàn.",
            help=doc_help("reports.content"),
        )
        st.text(f"Tìm thấy {len(report_files)} bản báo cáo được lưu trữ.")
        table_files = [
            {
                "Tên file": rf.filename,
                "Kích thước": f"{rf.size_bytes:,} bytes",
                "Cập nhật lần cuối": rf.modified_at,
            }
            for rf in report_files
        ]
        st.dataframe(table_files, use_container_width=True)

        st.subheader("Xem nội dung báo cáo (Đã khử nhạy cảm)")
        for chosen_report in report_files[:10]:
            with st.expander(f"📄 {chosen_report.filename} ({chosen_report.modified_at})"):
                report_body = read_redacted_report(chosen_report.full_path)
                st.download_button(
                    label=f"Tải về {chosen_report.filename}",
                    data=report_body,
                    file_name=chosen_report.filename,
                    mime="text/markdown",
                    icon=":material/download:",
                    key=f"dl_{chosen_report.filename}",
                )
                st.text(report_body)
