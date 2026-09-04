"""Vendors & Prompts page: manage AI analyzer backends, system prompts, and source providers."""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from ui._lib.config_bundle import is_safe_config_text
from ui._lib.docs import doc_help

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PROMPTS_DIR = _PROJECT_ROOT / "mti_digest" / "prompts"
_EXTRACT_PATH = _PROMPTS_DIR / "extract.md"
_SYNTHESIZE_PATH = _PROMPTS_DIR / "synthesize.md"

st.header("Vendors & Prompts")
st.caption(
    "Standardized AI plugin backends, extraction/synthesis prompts, and telemetry sources.",
    help=doc_help("config_bundle.member"),
)

environ = os.environ
tab_vendors, tab_prompts, tab_sources = st.tabs(
    [
        "AI Vendors (Backends)",
        "Prompts (Trích xuất & Tổng hợp)",
        "Info Sources (Nguồn tin)",
    ]
)

# TAB 1: AI VENDORS
with tab_vendors:
    st.subheader("Nhà cung cấp mô hình phân tích (Analyzer Plugins)")
    st.text(
        "Hệ thống MTI được thiết kế theo kiến trúc Hexagonal Architecture với cơ chế plugin cho bộ phân tích.\n"
        "Điều này cho phép thay thế hoặc luân chuyển linh hoạt giữa các backend AI mà không cần viết lại mã lõi."
    )

    st.info("Vendor hiện tại: codex | Model: gpt-5.6-luna | Trạng thái: Active")
    st.text(
        "Khả năng mở rộng plugins:\n"
        "- opencode: Dùng cho OpenCode local/hosted runner\n"
        "- claude: Anthropic Claude qua API / CLI\n"
        "- openai: OpenAI GPT-4o / O1 qua REST/SDK\n"
        "- ollama: Mô hình nội bộ on-premise (DeepSeek-R1 / Llama-3)"
    )

    st.subheader("Cấu hình chuyển đổi Analyzer")
    st.text(
        "Để chuyển đổi vendor phân tích (ví dụ khi Codex bị rate-limit hoặc hết quota):\n"
        "1. Vào trang Config bundle -> chọn file components.toml\n"
        "2. Thay đổi giá trị: analyzer = 'opencode' (hoặc vendor mong muốn)\n"
        "3. Trong providers.toml, khai báo các tham số tương ứng của provider đó\n"
        "4. Nhấn Validate và Save validated change để kích hoạt!"
    )

# TAB 2: PROMPTS
with tab_prompts:
    st.subheader("Quản lý System Prompts")
    st.text(
        "Các prompt định nghĩa ranh giới an toàn (fail-closed, untrusted evidence boundary)\n"
        "và hướng dẫn AI trích xuất sự việc chính xác theo schema v1."
    )

    prompt_choice = st.radio("Chọn prompt", ["extract.md", "synthesize.md"], horizontal=True)
    target_path = _EXTRACT_PATH if prompt_choice == "extract.md" else _SYNTHESIZE_PATH

    if not target_path.exists():
        st.error("Prompt file could not be found.")
    else:
        current_prompt = target_path.read_text(encoding="utf-8")
        if not is_safe_config_text(current_prompt, environ):
            st.error("Configuration content cannot be displayed.")
            st.stop()

        st.text(f"File: {target_path.relative_to(_PROJECT_ROOT)}")

        new_prompt_content = st.text_area(
            "Nội dung Prompt",
            value=current_prompt,
            height=300,
        )

        with st.form("save_prompt_form"):
            confirm_save_prompt = st.checkbox("Xác nhận cập nhật prompt này cho hệ thống phân tích")
            submit_save_prompt = st.form_submit_button("Lưu nội dung prompt")

        if submit_save_prompt:
            if not confirm_save_prompt:
                st.warning("Vui lòng xác nhận trước khi lưu.")
            elif not is_safe_config_text(new_prompt_content, environ):
                st.error("Configuration content cannot be displayed.")
            else:
                try:
                    target_path.write_text(new_prompt_content.strip() + "\n", encoding="utf-8")
                    st.success("Prompt was updated successfully.")
                except Exception:
                    st.error("Could not save prompt file.")

# TAB 3: INFO SOURCES
with tab_sources:
    st.subheader("Kênh thu thập thông tin (Source Plugins)")
    st.text(
        "MTI giám sát các nguồn dữ liệu an ninh mạng theo mô hình luồng (stream/micro-batch).\n"
        "Mỗi nguồn tin được định danh với checkpoint nhằm đảm bảo không xử lý lặp lại tin nhắn."
    )

    st.info("Kênh đang giám sát: Telegram Channel / Supergroup (với Checkpoint trong SQLite)")
    st.text(
        "Nguồn tin mở rộng tương lai:\n"
        "- Discord: Webhook / Bot reading announcement channels\n"
        "- RSS Feeds: CISA Advisories, Security Week, BleepingComputer\n"
        "- Custom Webhook: Nhận cảnh báo từ SIEM / SOC nội bộ"
    )
