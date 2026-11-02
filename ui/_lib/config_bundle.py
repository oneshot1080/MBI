"""Config bundle helpers for the admin UI."""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BUNDLE_FILES: tuple[str, ...] = (
    "service.toml",
    "runtime.toml",
    "components.toml",
    "pipeline.toml",
    "providers.toml",
    "resilience.toml",
    "retention.toml",
    "incidents.toml",
    "profiles/mti/runtime.toml",
    "profiles/mti/providers.toml",
    "profiles/mti/rules.toml",
    "profiles/sni/runtime.toml",
    "profiles/sni/providers.toml",
    "profiles/sni/rules.toml",
)

BUNDLE_DOCS: dict[str, dict[str, Any]] = {
    "vulnerability_report.md": {
        "title": "Prompt Báo cáo Lỗ hổng Bảo mật (Vulnerability Alert Prompt)",
        "summary": "Quy định vai trò, văn phong, quy tắc biên tập và schema cấu trúc JSON khi AI tạo dự thảo báo cáo Lỗ hổng bảo mật.",
        "parameters": [],
    },
    "prompts/vulnerability_report.md": {
        "title": "Prompt Báo cáo Lỗ hổng Bảo mật (Vulnerability Alert Prompt)",
        "summary": "Quy định vai trò, văn phong, quy tắc biên tập và schema cấu trúc JSON khi AI tạo dự thảo báo cáo Lỗ hổng bảo mật.",
        "parameters": [],
    },
    "malware_report.md": {
        "title": "Prompt Báo cáo Mã độc & Chiến dịch tấn công (Malware Alert Prompt)",
        "summary": "Quy định vai trò, văn phong, cấu trúc phân tích chuỗi tấn công và schema cấu trúc JSON khi AI tạo dự thảo báo cáo Mã độc.",
        "parameters": [],
    },
    "prompts/malware_report.md": {
        "title": "Prompt Báo cáo Mã độc & Chiến dịch tấn công (Malware Alert Prompt)",
        "summary": "Quy định vai trò, văn phong, cấu trúc phân tích chuỗi tấn công và schema cấu trúc JSON khi AI tạo dự thảo báo cáo Mã độc.",
        "parameters": [],
    },
    "rules.toml": {
        "title": "Bộ quy tắc nghiệp vụ & Phát hiện (Operational Rules & Detection)",
        "summary": "Quy tắc nghiệp vụ, danh mục thực thể theo dõi, chính sách điểm CVSS, trọng số mức ưu tiên và tiêu chí phát hiện theo từng kênh.",
        "parameters": [
            ("rules.priorities.critical", "Trọng số số học mức độ ưu tiên Khẩn cấp (Critical)."),
            ("rules.priorities.high", "Trọng số số học mức độ ưu tiên Cao (High)."),
            ("rules.priorities.medium", "Trọng số số học mức độ ưu tiên Trung bình (Medium)."),
            ("rules.priorities.low", "Trọng số số học mức độ ưu tiên Thấp (Low)."),
        ],
    },
    "service.toml": {
        "title": "Cấu hình Lập lịch & Chế độ Dịch vụ (Service Scheduling & Modes)",
        "summary": "Quản lý chế độ kích hoạt tổng thể của dịch vụ, múi giờ hoạt động, các ngày trong tuần được phép chạy, chu kỳ quét tin định kỳ (Triggered) và các thông số cho chế độ bắt tin thời gian thực (Realtime micro-batching).",
        "parameters": [
            (
                "service.mode",
                "Chế độ hoạt động của service ('triggered': quét định kỳ theo batch/cron; 'realtime': daemon chạy thường trực bắt tin tức thời).",
            ),
            (
                "service.timezone",
                "Múi giờ chuẩn dùng để tính toán lịch chạy và đóng dấu thời gian báo cáo (ví dụ: 'Asia/Ho_Chi_Minh').",
            ),
            (
                "service.active_days",
                "Danh sách các ngày trong tuần cho phép kích hoạt tiến trình quét và xuất bản tin (từ thứ Hai đến thứ Sáu).",
            ),
            (
                "service.trigger.schedule_type",
                "Kiểu lập lịch quét định kỳ ('structured': chạy theo khung giờ cố định trong ngày).",
            ),
            (
                "service.trigger.every_minutes",
                "Khoảng thời gian chu kỳ (phút) giữa mỗi lần tự động kích hoạt quét tin trong chế độ triggered (mặc định: 60 phút).",
            ),
            (
                "service.trigger.active_start",
                "Giờ bắt đầu khung thời gian kích hoạt quét theo lịch trong ngày (ví dụ: '07:00').",
            ),
            (
                "service.trigger.active_end",
                "Giờ kết thúc khung thời gian kích hoạt quét theo lịch trong ngày (ví dụ: '18:00').",
            ),
            (
                "service.realtime.active_start",
                "Giờ bắt đầu hoạt động của luồng xử lý realtime trong ngày (ví dụ: '08:00').",
            ),
            (
                "service.realtime.active_end",
                "Giờ kết thúc hoạt động của luồng xử lý realtime trong ngày (ví dụ: '19:00').",
            ),
            (
                "service.realtime.overnight_report_at",
                "Thời điểm tổng hợp và gửi báo cáo các tin tích luỹ qua đêm (ví dụ: '07:00').",
            ),
            (
                "service.realtime.morning_report_at",
                "Thời điểm tổng hợp và gửi báo cáo tổng quan đầu giờ sáng (ví dụ: '08:00').",
            ),
            (
                "service.realtime.dispatch_policy",
                "Chính sách phân phối thông báo realtime ('micro_batch': gom nhóm tin theo cụm ngắn trước khi gửi để tránh spam).",
            ),
            (
                "service.realtime.micro_batch_interval_minutes",
                "Khoảng thời gian gom cụm tin realtime (ví dụ: 10 phút/mẻ).",
            ),
        ],
    },
    "runtime.toml": {
        "title": "Cấu hình Thư mục Môi trường Thực thi (Runtime Directories)",
        "summary": "Khai báo các đường dẫn thư mục lưu trữ trạng thái hoạt động, dữ liệu làm việc tạm thời, checkpoint và thư mục lưu trữ các báo cáo / manifest đã xuất bản.",
        "parameters": [
            (
                "runtime.state_directory",
                "Thư mục gốc lưu trữ trạng thái bền vững của hệ thống (SQLite database state.sqlite, file state.json, audit log...).",
            ),
            (
                "runtime.work_directory",
                "Thư mục lưu các file xử lý trung gian, file nháp tạm thời trong quá trình pipeline thực thi.",
            ),
            (
                "runtime.report_directory",
                "Thư mục lưu trữ các bản báo cáo markdown đã kết xuất và manifest kiểm toán sau mỗi đợt chạy.",
            ),
        ],
    },
    "components.toml": {
        "title": "Cấu hình Thành phần Module & Plugins (Pluggable Architecture)",
        "summary": "Định nghĩa kiến trúc module và cắm ghép plugin cho toàn bộ pipeline, xác định adapter nguồn tin, engine AI phân tích, module hiển thị, module xuất bản và cơ chế lưu trữ.",
        "parameters": [
            (
                "components.source",
                "Plugin lấy dữ liệu nguồn vào (ví dụ: 'telegram' qua MTProto, 'discord', 'rss').",
            ),
            (
                "components.analyzer",
                "Plugin động cơ trí tuệ nhân tạo dùng để phân tích trích xuất và tổng hợp tin (ví dụ: 'codex' CLI, 'opencode', 'claude', 'openai').",
            ),
            (
                "components.renderer",
                "Module định dạng và kết xuất nội dung báo cáo đầu ra (ví dụ: 'markdown').",
            ),
            (
                "components.publisher",
                "Plugin xuất bản và gửi báo cáo tới kênh tiếp nhận mục tiêu (ví dụ: 'telegram' Bot API).",
            ),
            (
                "components.state_store",
                "Công nghệ lưu trữ trạng thái xử lý và checkpoint (ví dụ: 'sqlite').",
            ),
            (
                "components.report_store",
                "Module lưu trữ hồ sơ báo cáo đầu ra (ví dụ: 'filesystem' lưu trên đĩa cục bộ).",
            ),
        ],
    },
    "pipeline.toml": {
        "title": "Cấu hình Tải & Giới hạn Pipeline (Execution Bounds)",
        "summary": "Điều tiết kích thước lô tin và giới hạn độ dài văn bản gửi tới AI engine nhằm tối ưu hóa hiệu năng, độ trễ và kiểm soát hạn ngạch token.",
        "parameters": [
            (
                "pipeline.messages_per_batch",
                "Số lượng tin nhắn tối đa được gom vào một mẻ (batch) để gửi vào prompt trích xuất của AI trong một lần gọi (mặc định: 4 tin/lô).",
            ),
            (
                "pipeline.max_characters",
                "Giới hạn tối đa tổng số ký tự văn bản gửi sang mô hình AI trong một request, tránh tràn context window hoặc vượt hạn mức API.",
            ),
        ],
    },
    "providers.toml": {
        "title": "Cấu hình Kết nối & Xác thực Dịch vụ Ngoại vi (External Providers)",
        "summary": "Quản lý thông số kỹ thuật và biến môi trường xác thực cho các dịch vụ bên ngoài, bao gồm Telegram User Client (MTProto), Telegram Bot API và đường dẫn nhị phân/mô hình AI engine.",
        "parameters": [
            (
                "providers.telegram.api_id",
                "ID ứng dụng Telegram client (lấy từ my.telegram.org qua biến môi trường ${MTI_API_ID}).",
            ),
            (
                "providers.telegram.api_hash",
                "Chuỗi Hash bí mật của Telegram client (qua biến môi trường ${MTI_API_HASH}).",
            ),
            (
                "providers.telegram.session",
                "Chuỗi phiên đăng nhập (session string) của tài khoản User đọc tin tức (qua biến môi trường ${MTI_SOURCE_SESSION}).",
            ),
            (
                "providers.telegram.source_channel",
                "Tên username hoặc ID kênh Telegram nguồn cần lắng nghe (qua biến môi trường ${MTI_SOURCE_CHANNEL}).",
            ),
            (
                "providers.telegram.bot_token",
                "Token xác thực của Telegram Bot dùng để gửi báo cáo đầu ra (qua biến môi trường ${MTI_BOT_TOKEN}).",
            ),
            (
                "providers.telegram.destination_chat",
                "ID hoặc username nhóm chat/kênh Telegram nhận báo cáo và cảnh báo (qua biến môi trường ${MTI_DESTINATION_CHAT}).",
            ),
            (
                "providers.codex.binary",
                "Đường dẫn tới file thực thi nhị phân của Codex/LLM CLI runner (qua biến môi trường ${MTI_CODEX_BIN}).",
            ),
            (
                "providers.codex.model",
                "Tên mô hình AI được chỉ định sử dụng để phân tích tin tức (ví dụ: 'gpt-5.6-luna').",
            ),
            (
                "providers.codex.reasoning_effort",
                "Mức reasoning effort của Codex ('low', 'medium', 'high'); bỏ trống để dùng mặc định của Codex.",
            ),
            (
                "providers.agy.binary",
                "Đường dẫn thực thi nhị phân của Agy CLI runner (mặc định 'agy' hoặc đường dẫn cụ thể).",
            ),
            (
                "providers.agy.model",
                "Tên mô hình AI được chỉ định sử dụng cho Agy runner (ví dụ: 'gemini-3.8-flash-high', 'claude-sonnet-4-6').",
            ),
            (
                "providers.agy.reasoning_effort",
                "Mức reasoning effort của Agy ('low', 'medium', 'high', 'max'); bỏ trống để dùng mặc định của Agy.",
            ),
            (
                "providers.fallback.strategy",
                "Chiến lược xoay tua fallback: 'priority' (thử theo thứ tự ưu tiên) hoặc 'round_robin' (luân phiên).",
            ),
            (
                "providers.fallback.chain",
                "Danh sách thứ tự ưu tiên các AI runner khi phân tích (ví dụ: ['agy', 'codex', 'opencode']).",
            ),
            (
                "providers.opencode.binary",
                "Đường dẫn tới file thực thi nhị phân OpenCode CLI runner.",
            ),
            (
                "providers.opencode.model",
                "Tên mô hình AI được chỉ định sử dụng cho OpenCode (ví dụ: 'opencode/mimo-v2.5-free').",
            ),
            (
                "providers.opencode.reasoning_effort",
                "Mức reasoning effort của OpenCode ('low', 'medium', 'high'); bỏ trống để dùng mặc định.",
            ),
        ],
    },
    "profiles/mti/rules.toml": {
        "title": "Bộ quy tắc nghiệp vụ An ninh mạng MTI (Cybersecurity Ruleset & Catalogs)",
        "summary": "Quy tắc nghiệp vụ an ninh mạng cho kênh MTI Security, chứa danh mục các thực thể/hãng công nghệ cần theo dõi (vendors, platforms, products), chính sách điểm CVSS, trọng số mức ưu tiên và các quy tắc phát hiện lỗ hổng/mã độc.",
        "parameters": [
            (
                "rules.priorities",
                "Bảng ánh xạ thang điểm số học cho từng mức độ ưu tiên: critical (100), high (80), medium (50), low (20).",
            ),
            (
                "rules.evidence_policy.malware_novelty",
                "Chính sách yêu cầu bằng chứng đối với mã độc mới ('require-source-and-behavior' yêu cầu có nguồn tin cậy và mô tả hành vi).",
            ),
            (
                "rules.numeric_ranges.cvss_min",
                "Dải giá trị điểm số đánh giá lỗ hổng CVSS hợp lệ (từ 0.0 đến 10.0).",
            ),
            (
                "rules.catalogs.popular_products",
                "Danh mục thực thể các sản phẩm phần mềm, hệ điều hành phổ biến cần giám sát (Windows, Linux, iOS, Chrome...).",
            ),
            (
                "rules.catalogs.enterprise_platforms",
                "Danh mục thực thể các nền tảng doanh nghiệp trọng yếu (Kubernetes, Docker, vSphere, Oracle, SQL Server...).",
            ),
            (
                "rules.catalogs.technology_vendors",
                "Danh mục thực thể các hãng công nghệ lớn cần giám sát (Microsoft, Cisco, Oracle, Fortinet, Palo Alto, Google...).",
            ),
            (
                "rules.catalogs.banking_technology",
                "Danh mục thực thể các giải pháp công nghệ ngân hàng lõi & thanh toán (SWIFT, ISO 20022, Temenos, Finacle, HSM...).",
            ),
            (
                "rules.catalogs.asia_sea_countries",
                "Danh mục thực thể các quốc gia khu vực Châu Á - Đông Nam Á cần ưu tiên cảnh báo.",
            ),
            (
                "rules.catalogs.banking_targets",
                "Từ khoá thực thể mục tiêu ngân hàng, tổ chức tài chính.",
            ),
            (
                "rules.entries",
                "Danh sách các quy tắc phát hiện cụ thể (vulnerability-critical, vulnerability-high, popular-products, asia-malware...) kèm tiêu chí lọc.",
            ),
        ],
    },
    "profiles/sni/rules.toml": {
        "title": "Bộ quy tắc Chất lượng Dịch vụ Ngân hàng SNI (Banking Service Rules & Catalogs)",
        "summary": "Quy tắc giám sát chất lượng dịch vụ ngân hàng cho kênh SNI Service, chứa danh mục các dịch vụ ngân hàng số, kênh giao dịch và từ khóa phản ánh sự cố gián đoạn/khiếu nại của khách hàng.",
        "parameters": [
            (
                "rules.priorities",
                "Bảng ánh xạ thang điểm trọng số mức độ ưu tiên nghiệp vụ sự cố (critical, high, medium, low).",
            ),
            (
                "rules.evidence_policy.service_evidence",
                "Chính sách yêu cầu bằng chứng sự cố dịch vụ ('require-user-complaint-and-timestamp').",
            ),
            ("rules.numeric_ranges.cvss_min", "Dải giá trị điểm số hợp lệ."),
            (
                "rules.catalogs.banking_services",
                "Danh mục thực thể các sản phẩm/dịch vụ ngân hàng (Internet Banking, MB Bank App, Chuyển tiền 247, Thanh toán QR...).",
            ),
            (
                "rules.catalogs.digital_channels",
                "Danh mục thực thể các kênh giao diện người dùng (Mobile App, Web Banking, ATM, POS, Tổng đài Hotline...).",
            ),
            (
                "rules.catalogs.outage_terms",
                "Danh mục từ khóa biểu thị sự cố gián đoạn hệ thống (sập, lỗi hệ thống, không vào được, treo app, nghẽn mạng, timeout...).",
            ),
            (
                "rules.catalogs.transaction_error_terms",
                "Danh mục từ khóa phản ánh lỗi giao dịch tài chính (lỗi giao dịch, kẹt tiền, trừ tiền không nhận được, lỗi OTP...).",
            ),
            (
                "rules.catalogs.complaint_terms",
                "Danh mục từ khóa thể hiện khiếu nại, bức xúc của người dùng (khiếu nại, mất tiền, lừa đảo, hoàn tiền, tra soát...).",
            ),
            (
                "rules.catalogs.sentiment_levels",
                "Thang đo mức độ phản ứng cảm xúc của khách hàng (rất gay gắt, khẩn cấp, thất vọng...).",
            ),
            (
                "rules.entries",
                "Danh sách các quy tắc phân loại sự cố dịch vụ (service-outage-critical, transaction-failure-high...) dựa trên từ khoá tác động và dịch vụ ảnh hưởng.",
            ),
        ],
    },
    "resilience.toml": {
        "title": "Cấu hình Cơ chế Chịu lỗi & Thử lại (Fault Tolerance & Retry Policy)",
        "summary": "Thiết lập thời gian chờ tối đa và số lần thử lại tự động khi gọi AI CLI và gửi tin qua Telegram API, đảm bảo pipeline vận hành bền bỉ khi mạng chập chờn hoặc API bị chậm.",
        "parameters": [
            (
                "resilience.codex_timeout_seconds",
                "Thời gian tối đa (giây) chờ tiến trình AI CLI thực thi trước khi ngắt kết nối (mặc định: 600 giây = 10 phút).",
            ),
            (
                "resilience.codex_max_attempts",
                "Số lần thử lại tối đa nếu tiến trình AI CLI gặp lỗi thoát hoặc timeout (mặc định: 1 lần).",
            ),
            (
                "resilience.delivery_max_attempts",
                "Số lần thử lại tối đa khi gửi tin nhắn báo cáo qua Telegram API thất bại (mặc định: 3 lần).",
            ),
            (
                "resilience.delivery_retry_delay_seconds",
                "Thời gian chờ (giây) giữa các lần thử lại gửi tin nhắn qua Telegram (mặc định: 2.0 giây).",
            ),
            (
                "resilience.catch_up_page_messages",
                "Số lượng tin tối đa trong một trang batch khi chạy xử lý tin tồn đọng (mặc định: 100 tin).",
            ),
            (
                "resilience.analysis_max_parallel_chunks",
                "Số lượng chunk tin nhắn được phân tích song song đồng thời qua AI (mặc định: 2 luồng).",
            ),
            (
                "resilience.max_catch_up_messages",
                "Giới hạn tối đa tổng số tin tồn đọng được phép bắt kịp trong một lần chạy (mặc định: 2000 tin).",
            ),
        ],
    },
    "retention.toml": {
        "title": "Chính sách Lưu trữ & Dọn dẹp Dữ liệu (Data Retention Policy)",
        "summary": "Kiểm soát thời hạn lưu trữ các file báo cáo kết xuất và manifest kiểm toán trên máy chủ để tối ưu hóa không gian lưu trữ ổ cứng.",
        "parameters": [
            (
                "retention.report_days",
                "Số ngày tối đa lưu giữ các file báo cáo và manifest trong thư mục reports (mặc định: 30 ngày, các file cũ hơn sẽ được tự động dọn dẹp).",
            ),
        ],
    },
    "incidents.toml": {
        "title": "Cấu hình Tương quan & Vòng đời Sự việc (Incident Tracking & Lifecycle)",
        "summary": "Quản lý cơ chế hợp nhất và theo dõi vòng đời sự việc an ninh mạng, cấu hình ngưỡng nhận dạng tương đồng, thời gian sống (TTL) của các chiến dịch tấn công và định nghĩa các sự kiện trọng yếu (Material Facts).",
        "parameters": [
            (
                "incidents.mode",
                "Chế độ hoạt động của module theo dõi sự việc ('shadow': ghi nhận và đánh giá song song vào DB mà không can thiệp xuất bản; 'active': bật đầy đủ cơ chế dedup/cập nhật sự việc).",
            ),
            (
                "incidents.identity_threshold",
                "Ngưỡng tin cậy (0.0 - 1.0) để AI xác định hai tin nhắn khác nhau cùng mô tả một sự việc duy nhất (mặc định: 0.95).",
            ),
            (
                "incidents.duplicate_threshold",
                "Ngưỡng tin cậy xác định tin tức trùng lặp hoàn toàn để loại bỏ khỏi thông báo (mặc định: 0.98).",
            ),
            (
                "incidents.entity_aliases",
                "Bảng từ điển đồng nghĩa của các thực thể nhóm tấn công hoặc mã độc để hợp nhất tên gọi (ví dụ: 'lockbit 3.0' = 'lockbit').",
            ),
        ],
    },
}


CONFIG_FIELD_SCHEMA: dict[str, dict[str, Any]] = {
    "service.mode": {"control_type": "select", "options": ["triggered", "realtime"], "required": True, "label": "Chế độ dịch vụ"},
    "service.timezone": {"control_type": "string", "required": True, "label": "Múi giờ"},
    "service.active_days": {"control_type": "string_list", "required": True, "label": "Ngày hoạt động"},
    "service.trigger.schedule_type": {"control_type": "select", "options": ["structured"], "required": True, "label": "Kiểu lịch triggered"},
    "service.trigger.every_minutes": {"control_type": "integer", "required": True, "label": "Chu kỳ triggered (phút)"},
    "service.trigger.active_start": {"control_type": "time", "required": True, "label": "Giờ bắt đầu triggered"},
    "service.trigger.active_end": {"control_type": "time", "required": True, "label": "Giờ kết thúc triggered"},
    "service.realtime.dispatch_policy": {"control_type": "select", "options": ["micro_batch"], "required": True, "label": "Chính sách realtime"},
    "service.realtime.micro_batch_interval_minutes": {"control_type": "integer", "required": True, "label": "Chu kỳ micro-batch (phút)"},
    "service.realtime.active_start": {"control_type": "time", "required": True, "label": "Giờ bắt đầu realtime"},
    "service.realtime.active_end": {"control_type": "time", "required": True, "label": "Giờ kết thúc realtime"},
    "service.realtime.overnight_report_at": {"control_type": "time", "required": True, "label": "Giờ báo cáo qua đêm"},
    "service.realtime.morning_report_at": {"control_type": "time", "required": True, "label": "Giờ báo cáo buổi sáng"},
    "components.source": {"control_type": "select", "options": [], "required": True, "label": "Nguồn dữ liệu"},
    "components.analyzer": {"control_type": "select", "options": [], "required": True, "label": "Động cơ phân tích"},
    "components.renderer": {"control_type": "select", "options": [], "required": True, "label": "Bộ kết xuất"},
    "components.publisher": {"control_type": "select", "options": [], "required": True, "label": "Kênh xuất bản"},
    "components.state_store": {"control_type": "select", "options": [], "required": True, "label": "Kho trạng thái"},
    "components.report_store": {"control_type": "select", "options": [], "required": True, "label": "Kho báo cáo"},
    "pipeline.messages_per_batch": {"control_type": "integer", "required": True, "label": "Số tin mỗi batch"},
    "pipeline.max_characters": {"control_type": "integer", "required": True, "label": "Số ký tự tối đa"},
    "pipeline.emit_batch_report": {"control_type": "boolean", "required": False, "label": "Xuất báo cáo theo từng batch"},
    "providers.codex.reasoning_effort": {"control_type": "select", "options": ["", "low", "medium", "high"], "required": False, "label": "Mức suy luận Codex"},
    "providers.agy.binary": {"control_type": "string", "required": False, "label": "Đường dẫn Agy CLI"},
    "providers.agy.model": {"control_type": "string", "required": False, "label": "Mô hình Agy"},
    "providers.agy.reasoning_effort": {"control_type": "select", "options": ["", "low", "medium", "high", "max"], "required": False, "label": "Mức suy luận Agy"},
    "providers.fallback.strategy": {"control_type": "select", "options": ["priority", "round_robin"], "required": True, "label": "Chiến lược xoay tua"},
    "providers.fallback.chain": {"control_type": "string_list", "required": True, "label": "Chuỗi xoay tua (Fallback Chain)"},
    "providers.opencode.binary": {"control_type": "string", "required": False, "label": "Đường dẫn OpenCode CLI"},
    "providers.opencode.model": {"control_type": "string", "required": False, "label": "Mô hình OpenCode"},
    "providers.opencode.reasoning_effort": {"control_type": "select", "options": ["", "low", "medium", "high"], "required": False, "label": "Mức suy luận OpenCode"},
    "resilience.codex_timeout_seconds": {"control_type": "integer", "required": True, "label": "Thời gian chờ AI (giây)"},
    "resilience.codex_max_attempts": {"control_type": "integer", "required": True, "label": "Số lần thử lại AI tối đa"},
    "resilience.delivery_max_attempts": {"control_type": "integer", "required": True, "label": "Số lần thử gửi tối đa"},
    "resilience.delivery_retry_delay_seconds": {"control_type": "number", "required": True, "label": "Độ trễ thử lại gửi (giây)"},
    "resilience.catch_up_page_messages": {"control_type": "integer", "required": True, "label": "Số tin mỗi trang catch-up"},
    "resilience.analysis_max_parallel_chunks": {"control_type": "integer", "required": True, "label": "Số luồng phân tích song song"},
    "resilience.max_catch_up_messages": {"control_type": "integer", "required": True, "label": "Giới hạn tối đa tin catch-up"},
    "incidents.mode": {"control_type": "select", "options": ["enforce", "shadow", "disabled"], "required": True, "label": "Chế độ quản lý sự cố"},
    "incidents.identity_threshold": {"control_type": "number", "required": True, "label": "Ngưỡng định danh sự cố"},
    "incidents.duplicate_threshold": {"control_type": "number", "required": True, "label": "Ngưỡng tin trùng lặp"},
    "incidents.summary.enabled": {"control_type": "boolean", "required": False, "label": "Bật tổng hợp sự cố"},
    "incidents.summary.daily_at": {"control_type": "time", "required": False, "label": "Giờ tổng hợp sự cố"},
    "incidents.summary.destination": {"control_type": "select", "options": ["admin_console", "destination_chat"], "required": False, "label": "Kênh nhận tổng hợp"},
    "retention.report_days": {"control_type": "integer", "required": True, "label": "Số ngày lưu trữ báo cáo"},
    "rules.numeric_ranges.cvss_min": {"control_type": "number_list", "required": False, "label": "Khoảng điểm CVSS"},
}


@dataclass(frozen=True, slots=True)
class TomlParamDoc:
    """Metadata and documentation for a single parameter in a TOML file."""

    key: str
    section: str
    name: str
    doc: str
    value: Any
    value_type: str
    raw_value: str
    label: str
    control_type: str
    required: bool
    options: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TomlDocStructure:
    """File-level documentation and parsed parameter breakdown extracted from TOML doc comments."""

    title: str
    summary: str
    parameters: tuple[TomlParamDoc, ...]


def format_toml_value(val: Any) -> str:
    """Serialize a Python value to clean TOML literal syntax."""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, str):
        escaped = val.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if isinstance(val, list):
        items = [format_toml_value(it) for it in val]
        return f"[{', '.join(items)}]"
    if isinstance(val, dict):
        items = [f"{k} = {format_toml_value(v)}" for k, v in val.items()]
        return f"{{{', '.join(items)}}}"
    return str(val)


def _parse_doc_tag(stripped: str) -> tuple[str, str] | None:
    """Extract tag name and payload from structured doc comment line."""
    if stripped.startswith("# @title:"):
        return "title", stripped[len("# @title:") :].strip()
    if stripped.startswith("# @doc:file"):
        return "title", stripped[len("# @doc:file") :].strip()
    if stripped.startswith("# @description:"):
        return "summary", stripped[len("# @description:") :].strip()
    if stripped.startswith("# @summary:"):
        return "summary", stripped[len("# @summary:") :].strip()
    if stripped.startswith("# @doc:summary"):
        return "summary", stripped[len("# @doc:summary") :].strip()
    if stripped.startswith("# @doc:"):
        return "doc", stripped[len("# @doc:") :].strip()
    return None


def _consume_multiline_value(lines: list[str], start_idx: int, initial_val: str) -> tuple[str, int]:
    """Collect multiline array/table value and return the combined string and final line index."""
    val_lines = [initial_val]
    idx = start_idx
    if initial_val.startswith("[") and not initial_val.endswith("]"):
        open_brackets = initial_val.count("[") - initial_val.count("]")
        while idx + 1 < len(lines) and open_brackets > 0:
            idx += 1
            next_line = lines[idx].strip()
            val_lines.append(next_line)
            open_brackets += next_line.count("[") - next_line.count("]")
    return " ".join(val_lines), idx


def _parse_toml_value_and_type(raw_val_str: str, fallback_raw: str) -> tuple[Any, str]:
    """Parse raw TOML string into Python object and type label."""
    try:
        parsed_dict = tomllib.loads(f"v = {raw_val_str}")
        parsed_val = parsed_dict.get("v")
    except Exception:
        parsed_val = fallback_raw

    if isinstance(parsed_val, bool):
        val_type = "bool"
    elif isinstance(parsed_val, int):
        val_type = "int"
    elif isinstance(parsed_val, float):
        val_type = "float"
    elif isinstance(parsed_val, list):
        val_type = "list"
    elif isinstance(parsed_val, dict):
        val_type = "dict"
    else:
        val_type = "str"
    return parsed_val, val_type


def _inferred_control(value: Any, value_type: str) -> str:
    if value_type == "bool":
        return "boolean"
    if value_type == "int":
        return "integer"
    if value_type == "float":
        return "number"
    if value_type == "list":
        if isinstance(value, list) and value and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value):
            return "number_list"
        return "string_list"
    return "string"


def _field_metadata(key: str, value: Any, value_type: str) -> dict[str, Any]:
    configured = CONFIG_FIELD_SCHEMA.get(key, {})
    return {
        "label": configured.get("label", key.rsplit(".", 1)[-1].replace("_", " ").title()),
        "control_type": configured.get("control_type", _inferred_control(value, value_type)),
        "required": bool(configured.get("required", False)),
        "options": tuple(str(option) for option in configured.get("options", ())),
    }


def parse_toml_doc(content: str, filename: str = "") -> TomlDocStructure:
    """Dynamically parse structured doc comments (# @title, # @description, # @doc) from TOML."""
    title = ""
    summary = ""
    parameters: list[TomlParamDoc] = []

    fallback_info = BUNDLE_DOCS.get(filename) or BUNDLE_DOCS.get(Path(filename).name, {})
    fallback_params: dict[str, str] = {
        str(k): str(d) for k, d in fallback_info.get("parameters", [])
    }

    current_section = ""
    current_array_root = ""
    current_array_idx = -1
    array_counts: dict[str, int] = {}
    pending_docs: list[str] = []

    lines = content.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        tag_info = _parse_doc_tag(stripped)
        if tag_info:
            tag, val = tag_info
            if tag == "title":
                title = val
            elif tag == "summary":
                summary = (summary + " " + val).strip() if summary else val
            elif tag == "doc":
                pending_docs.append(val)
            i += 1
            continue

        if stripped.startswith("[[") and stripped.endswith("]]"):
            array_match = re.match(r"^\[\[([A-Za-z0-9_.\-]+)\]\]$", stripped)
            if array_match:
                sec_name = array_match.group(1)
                array_counts[sec_name] = array_counts.get(sec_name, -1) + 1
                current_array_root = sec_name
                current_array_idx = array_counts[sec_name]
                current_section = f"{sec_name}[{current_array_idx}]"
            i += 1
            continue

        if stripped.startswith("[") and stripped.endswith("]"):
            sec_match = re.match(r"^\[([A-Za-z0-9_.\-]+)\]$", stripped)
            if sec_match:
                sec_name = sec_match.group(1)
                if current_array_root and sec_name.startswith(current_array_root + "."):
                    sub = sec_name[len(current_array_root) + 1 :]
                    current_section = f"{current_array_root}[{current_array_idx}].{sub}"
                else:
                    current_section = sec_name
                    current_array_root = ""
            i += 1
            continue

        kv_match = re.match(r"^([A-Za-z0-9_\-]+)\s*=\s*(.*)$", stripped)
        if kv_match:
            key_name = kv_match.group(1)
            rest = kv_match.group(2).strip()
            raw_val_str, i = _consume_multiline_value(lines, i, rest)
            parsed_val, val_type = _parse_toml_value_and_type(raw_val_str, rest)

            full_key = f"{current_section}.{key_name}" if current_section else key_name
            doc_text = " ".join(pending_docs) if pending_docs else fallback_params.get(full_key, "")
            pending_docs = []
            field_metadata = _field_metadata(full_key, parsed_val, val_type)

            parameters.append(
                TomlParamDoc(
                    key=full_key,
                    section=current_section,
                    name=key_name,
                    doc=doc_text,
                    value=parsed_val,
                    value_type=val_type,
                    raw_value=raw_val_str,
                    **field_metadata,
                )
            )
            i += 1
            continue

        if not stripped.startswith("#"):
            pending_docs = []

        i += 1

    final_title = title or str(fallback_info.get("title", filename))
    final_summary = summary or str(fallback_info.get("summary", ""))

    return TomlDocStructure(
        title=final_title,
        summary=final_summary,
        parameters=tuple(parameters),
    )


def update_toml_parameters(content: str, updated_params: dict[str, Any]) -> str:
    """Update TOML parameter values in-place while preserving comments and layout."""
    lines = content.splitlines()
    output_lines: list[str] = []
    current_section = ""
    current_array_root = ""
    current_array_idx = -1
    array_counts: dict[str, int] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("[[") and stripped.endswith("]]"):
            array_match = re.match(r"^\[\[([A-Za-z0-9_.\-]+)\]\]$", stripped)
            if array_match:
                sec_name = array_match.group(1)
                array_counts[sec_name] = array_counts.get(sec_name, -1) + 1
                current_array_root = sec_name
                current_array_idx = array_counts[sec_name]
                current_section = f"{sec_name}[{current_array_idx}]"
            output_lines.append(line)
            i += 1
            continue

        if stripped.startswith("[") and stripped.endswith("]"):
            sec_match = re.match(r"^\[([A-Za-z0-9_.\-]+)\]$", stripped)
            if sec_match:
                sec_name = sec_match.group(1)
                if current_array_root and sec_name.startswith(current_array_root + "."):
                    sub = sec_name[len(current_array_root) + 1 :]
                    current_section = f"{current_array_root}[{current_array_idx}].{sub}"
                else:
                    current_section = sec_name
                    current_array_root = ""
            output_lines.append(line)
            i += 1
            continue

        kv_match = re.match(r"^(\s*)([A-Za-z0-9_\-]+)\s*=\s*(.*)$", line)
        if kv_match:
            indent = kv_match.group(1)
            key_name = kv_match.group(2)
            val_part = kv_match.group(3).strip()

            skip_count = 0
            if val_part.startswith("[") and not val_part.endswith("]"):
                open_brackets = val_part.count("[") - val_part.count("]")
                while i + skip_count + 1 < len(lines) and open_brackets > 0:
                    skip_count += 1
                    next_line = lines[i + skip_count].strip()
                    open_brackets += next_line.count("[") - next_line.count("]")

            full_key = f"{current_section}.{key_name}" if current_section else key_name

            if full_key in updated_params:
                new_val = updated_params[full_key]
                formatted_val = format_toml_value(new_val)
                output_lines.append(f"{indent}{key_name} = {formatted_val}")
                i += 1 + skip_count
                continue
            elif key_name in updated_params and not current_section:
                new_val = updated_params[key_name]
                formatted_val = format_toml_value(new_val)
                output_lines.append(f"{indent}{key_name} = {formatted_val}")
                i += 1 + skip_count
                continue
            else:
                for k in range(1 + skip_count):
                    output_lines.append(lines[i + k])
                i += 1 + skip_count
                continue

        output_lines.append(line)
        i += 1

    return "\n".join(output_lines) + ("\n" if content.endswith("\n") else "")


def serialize_toml_doc(doc: TomlDocStructure) -> dict[str, Any]:
    """Return the safe typed form schema consumed by the admin console."""
    return {
        "title": doc.title,
        "summary": doc.summary,
        "parameters": [
            {
                "key": parameter.key,
                "label": parameter.label,
                "description": parameter.doc,
                "value": parameter.value,
                "control_type": parameter.control_type,
                "required": parameter.required,
                "options": list(parameter.options),
            }
            for parameter in doc.parameters
        ],
    }


def get_bundle_file_doc(name: str, content: str | None = None) -> dict[str, Any] | None:
    """Return the structured purpose and parameter breakdown for a bundle member."""
    if content:
        doc_struct = parse_toml_doc(content, name)
        return {
            "title": doc_struct.title,
            "summary": doc_struct.summary,
            "parameters": [(p.key, p.doc) for p in doc_struct.parameters],
        }
    return BUNDLE_DOCS.get(name) or BUNDLE_DOCS.get(Path(name).name)


_DEFAULT_STATE_ROOT = (
    Path("/var/lib/mbi")
    if Path("/var/lib/mbi").is_dir()
    else (
        Path(__file__).resolve().parents[2] / "data"
        if (Path(__file__).resolve().parents[2] / "data").is_dir() or os.name == "nt"
        else Path("/var/lib/mti-digest")
    )
)
_STATE_DIR_ENV = "MTI_STATE_DIR"
_CONFIG_ENVIRONMENT_NAMES = (
    "MTI_API_ID",
    "MTI_API_HASH",
    "MTI_SOURCE_SESSION",
    "SNI_SOURCE_SESSION",
    "MTI_SOURCE_CHANNEL",
    "MTI_BOT_TOKEN",
    "MTI_DESTINATION_CHAT",
    "MTI_CODEX_BIN",
)


def _find_config_root(base: Path) -> Path:
    curr = base
    while curr != curr.parent:
        if (curr / "schema.json").is_file() or (curr / "channel_profiles.json").is_file():
            return curr
        curr = curr.parent
    return base


def bundle_file_path(config_path: Path, name: str) -> Path:
    """Resolve one bundle member relative to the entrypoint config or config root."""
    target = (config_path.parent / name).resolve()
    if target.exists():
        return target
    config_root = _find_config_root(config_path.parent)
    cand = (config_root / name).resolve()
    if cand.exists():
        return cand
    return target


def read_bundle_file(config_path: Path, name: str) -> str:
    """Read one TOML bundle member as text."""
    return declared_member(config_path, name).read_text(encoding="utf-8")


def declared_members(config_path: Path) -> tuple[str, ...]:
    """Return the fixed UI member names declared by the production entrypoint."""
    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ValueError("production configuration is invalid") from error
    includes = document.get("includes")
    if not isinstance(includes, list) or any(not isinstance(item, str) for item in includes):
        raise ValueError("production configuration includes are invalid")
    approved: list[str] = []
    for item in includes:
        base_name = Path(item).name
        if item in BUNDLE_FILES or base_name in BUNDLE_FILES or item.startswith("profiles/"):
            approved.append(item)
    return tuple(approved)


def declared_member(config_path: Path, name: str) -> Path:
    """Resolve one statically approved member that the entrypoint declares."""
    members = declared_members(config_path)
    matched: str | None = None
    name_base = Path(name).name
    for m in members:
        if m == name or Path(m).name == name_base or m.endswith(name) or name.endswith(m):
            matched = m
            break
    if matched is None:
        raise ValueError("configuration member is not declared")
    target = (config_path.parent / matched).resolve()
    config_root = _find_config_root(config_path.parent)
    try:
        target.relative_to(config_root)
    except ValueError:
        try:
            target.relative_to(config_path.parent)
        except ValueError:
            raise ValueError("configuration member is unsafe")
    if target.is_symlink():
        raise ValueError("configuration member is unsafe")
    return target


def is_safe_config_text(content: str, environ: Mapping[str, str]) -> bool:
    """Allow source display only when it contains no resolved configuration values."""
    return "\x00" not in content and not any(
        value and value in content
        for name in _CONFIG_ENVIRONMENT_NAMES
        if (value := environ.get(name)) is not None
    )


def resolve_state_dir(configured: str, environ: Mapping[str, str]) -> Path:
    """Resolve the effective state directory without touching secrets."""
    if configured.strip():
        return Path(configured.strip())
    raw = environ.get("MBI_STATE_DIR") or environ.get(_STATE_DIR_ENV, str(_DEFAULT_STATE_ROOT))
    return Path(raw) if raw.strip() else _DEFAULT_STATE_ROOT


def resolve_profile_database(
    profile_id: str,
    environ: Mapping[str, str] | None = None,
    state_dir: Path | None = None,
) -> Path | None:
    """Resolve SQLite database path for a given profile."""
    import os

    env = os.environ if environ is None else environ

    raw_sdir = env.get("MBI_STATE_DIR") or env.get(_STATE_DIR_ENV)
    sdir_override = state_dir or (Path(raw_sdir.strip()) if raw_sdir and raw_sdir.strip() else None)
    if sdir_override is not None:
        local_candidates = [
            sdir_override / profile_id / "state.sqlite",
            sdir_override / profile_id / f"{profile_id}-state.sqlite",
            sdir_override / f"{profile_id}-state.sqlite",
            sdir_override / profile_id / "mti-state.sqlite",
            sdir_override / "mti-state.sqlite" if profile_id == "mti" else None,
        ]
        found_local = next((p for p in local_candidates if p is not None and p.is_file()), None)
        if found_local is not None:
            return found_local
        return None

    # 1. Inspect profile runtime.toml
    configured_root = env.get("MBI_CONFIG_ROOT", "").strip()
    candidate_dirs = [Path(configured_root)] if configured_root else []
    candidate_dirs.extend((Path("config/profiles"), Path(__file__).resolve().parents[2] / "config" / "profiles"))
    for cdir in candidate_dirs:
        rt_file = cdir / profile_id / "runtime.toml"
        if rt_file.is_file():
            try:
                data = tomllib.loads(rt_file.read_text(encoding="utf-8"))
                db_val = data.get("runtime", {}).get("database")
                if db_val:
                    candidate_p = Path(db_val) if Path(db_val).is_absolute() else (Path.cwd() / db_val).resolve()
                    if candidate_p.is_file():
                        return candidate_p
            except Exception:
                pass

    # 2. Check candidate paths on disk
    sdir = state_dir or resolve_state_dir("", env)
    candidates = [
        sdir / profile_id / "state.sqlite",
        sdir / profile_id / f"{profile_id}-state.sqlite",
        sdir / f"{profile_id}-state.sqlite",
        sdir / profile_id / "mti-state.sqlite",
        sdir / "mti-state.sqlite" if profile_id == "mti" else None,
        Path(f"/var/lib/{profile_id}/{profile_id}-state.sqlite"),
        Path(f"/var/lib/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mbi/{profile_id}/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mbi/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mti-digest/{profile_id}/mti-state.sqlite"),
    ]
    for c in candidates:
        if c and c.is_file():
            return c
    return None


def resolve_profile_reports_dir(
    profile_id: str,
    environ: Mapping[str, str] | None = None,
    state_dir: Path | None = None,
) -> Path:
    """Resolve reports directory for a given profile."""
    import os

    env = os.environ if environ is None else environ

    # Check explicit state_dir or MBI_STATE_DIR first if provided
    sdir_override = state_dir or (Path(env["MBI_STATE_DIR"]) if env.get("MBI_STATE_DIR") else None)
    if sdir_override is not None:
        local_candidates = [
            sdir_override / profile_id / "state.sqlite",
            sdir_override / profile_id / f"{profile_id}-state.sqlite",
            sdir_override / f"{profile_id}-state.sqlite",
            sdir_override / profile_id / "mti-state.sqlite",
            sdir_override / "mti-state.sqlite" if profile_id == "mti" else None,
        ]
        found_local = next((p for p in local_candidates if p is not None and p.is_file()), None)
        if found_local is not None:
            return found_local

    # 1. Inspect profile runtime.toml
    configured_root = env.get("MBI_CONFIG_ROOT", "").strip()
    candidate_dirs = [Path(configured_root)] if configured_root else []
    candidate_dirs.extend((Path("config/profiles"), Path(__file__).resolve().parents[2] / "config" / "profiles"))
    for cdir in candidate_dirs:
        rt_file = cdir / profile_id / "runtime.toml"
        if rt_file.is_file():
            try:
                data = tomllib.loads(rt_file.read_text(encoding="utf-8"))
                rep_val = data.get("runtime", {}).get("report_directory")
                if rep_val and Path(rep_val).is_dir():
                    return Path(rep_val)
            except Exception:
                pass

    # 2. Check candidate paths on disk
    sdir = state_dir or resolve_state_dir("", env)
    candidates = [
        Path(f"/var/lib/{profile_id}/reports"),
        Path(f"/var/lib/mbi/{profile_id}/reports"),
        sdir / profile_id / "reports",
        sdir / f"reports_{profile_id}",
        sdir / "reports" if profile_id == "mti" else None,
        Path(f"/var/lib/mti-digest/{profile_id}/reports"),
        Path("/var/lib/mti-digest/reports") if profile_id == "mti" else None,
    ]
    for c in candidates:
        if c and c.is_dir():
            return c
    return sdir / profile_id / "reports" if profile_id != "mti" else sdir / "reports"


def summarize_config(config_path: Path, environ: Mapping[str, str]) -> dict[str, str]:
    """Load the typed production config and return display-safe summary.

    .. deprecated::
        Legacy helper for single-profile config bundles. Use profile-based runtime loaders instead.
    """
    from mbi.configuration.loader import load_production_config

    config = load_production_config(config_path, environ)
    return {
        "mode": str(config.service.mode),
        "state_directory": str(config.runtime.state_directory),
        "incident_mode": str(config.incidents.mode),
    }
