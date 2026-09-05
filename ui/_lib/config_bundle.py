"""Config bundle helpers for the admin UI."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

BUNDLE_FILES: tuple[str, ...] = (
    "service.toml",
    "runtime.toml",
    "components.toml",
    "pipeline.toml",
    "providers.toml",
    "mti_digest_rules.toml",
    "sni_service_rules.toml",
    "resilience.toml",
    "retention.toml",
    "incidents.toml",
)

BUNDLE_DOCS: dict[str, dict[str, Any]] = {
    "service.toml": {
        "title": "Cấu hình Lập lịch & Chế độ Dịch vụ (Service Scheduling & Modes)",
        "summary": "Quản lý chế độ kích hoạt tổng thể của dịch vụ, múi giờ hoạt động, các ngày trong tuần được phép chạy, chu kỳ quét tin định kỳ (Triggered) và các thông số cho chế độ bắt tin thời gian thực (Realtime micro-batching).",
        "parameters": [
            ("service.mode", "Chế độ hoạt động của service ('triggered': quét định kỳ theo batch/cron; 'realtime': daemon chạy thường trực bắt tin tức thời)."),
            ("service.timezone", "Múi giờ chuẩn dùng để tính toán lịch chạy và đóng dấu thời gian báo cáo (ví dụ: 'Asia/Ho_Chi_Minh')."),
            ("service.active_days", "Danh sách các ngày trong tuần cho phép kích hoạt tiến trình quét và xuất bản tin (từ thứ Hai đến thứ Sáu)."),
            ("service.trigger.schedule_type", "Kiểu lập lịch quét định kỳ ('structured': chạy theo khung giờ cố định trong ngày)."),
            ("service.trigger.every_minutes", "Khoảng thời gian chu kỳ (phút) giữa mỗi lần tự động kích hoạt quét tin trong chế độ triggered (mặc định: 60 phút)."),
            ("service.trigger.active_start", "Giờ bắt đầu khung thời gian kích hoạt quét theo lịch trong ngày (ví dụ: '07:00')."),
            ("service.trigger.active_end", "Giờ kết thúc khung thời gian kích hoạt quét theo lịch trong ngày (ví dụ: '18:00')."),
            ("service.realtime.active_start", "Giờ bắt đầu hoạt động của luồng xử lý realtime trong ngày (ví dụ: '08:00')."),
            ("service.realtime.active_end", "Giờ kết thúc hoạt động của luồng xử lý realtime trong ngày (ví dụ: '19:00')."),
            ("service.realtime.overnight_report_at", "Thời điểm tổng hợp và gửi báo cáo các tin tích luỹ qua đêm (ví dụ: '07:00')."),
            ("service.realtime.morning_report_at", "Thời điểm tổng hợp và gửi báo cáo tổng quan đầu giờ sáng (ví dụ: '08:00')."),
            ("service.realtime.dispatch_policy", "Chính sách phân phối thông báo realtime ('micro_batch': gom nhóm tin theo cụm ngắn trước khi gửi để tránh spam)."),
            ("service.realtime.micro_batch_interval_minutes", "Khoảng thời gian gom cụm tin realtime (ví dụ: 10 phút/mẻ)."),
        ],
    },
    "runtime.toml": {
        "title": "Cấu hình Thư mục Môi trường Thực thi (Runtime Directories)",
        "summary": "Khai báo các đường dẫn thư mục lưu trữ trạng thái hoạt động, dữ liệu làm việc tạm thời, checkpoint và thư mục lưu trữ các báo cáo / manifest đã xuất bản.",
        "parameters": [
            ("runtime.state_directory", "Thư mục gốc lưu trữ trạng thái bền vững của hệ thống (SQLite database state.sqlite, file state.json, audit log...)."),
            ("runtime.work_directory", "Thư mục lưu các file xử lý trung gian, file nháp tạm thời trong quá trình pipeline thực thi."),
            ("runtime.report_directory", "Thư mục lưu trữ các bản báo cáo markdown đã kết xuất và manifest kiểm toán sau mỗi đợt chạy."),
        ],
    },
    "components.toml": {
        "title": "Cấu hình Thành phần Module & Plugins (Pluggable Architecture)",
        "summary": "Định nghĩa kiến trúc module và cắm ghép plugin cho toàn bộ pipeline, xác định adapter nguồn tin, engine AI phân tích, module hiển thị, module xuất bản và cơ chế lưu trữ.",
        "parameters": [
            ("components.source", "Plugin lấy dữ liệu nguồn vào (ví dụ: 'telegram' qua MTProto, 'discord', 'rss')."),
            ("components.analyzer", "Plugin động cơ trí tuệ nhân tạo dùng để phân tích trích xuất và tổng hợp tin (ví dụ: 'codex' CLI, 'opencode', 'claude', 'openai')."),
            ("components.renderer", "Module định dạng và kết xuất nội dung báo cáo đầu ra (ví dụ: 'markdown')."),
            ("components.publisher", "Plugin xuất bản và gửi báo cáo tới kênh tiếp nhận mục tiêu (ví dụ: 'telegram' Bot API)."),
            ("components.state_store", "Công nghệ lưu trữ trạng thái xử lý và checkpoint (ví dụ: 'sqlite')."),
            ("components.report_store", "Module lưu trữ hồ sơ báo cáo đầu ra (ví dụ: 'filesystem' lưu trên đĩa cục bộ)."),
        ],
    },
    "pipeline.toml": {
        "title": "Cấu hình Tải & Giới hạn Pipeline (Execution Bounds)",
        "summary": "Điều tiết kích thước lô tin và giới hạn độ dài văn bản gửi tới AI engine nhằm tối ưu hóa hiệu năng, độ trễ và kiểm soát hạn ngạch token.",
        "parameters": [
            ("pipeline.messages_per_batch", "Số lượng tin nhắn tối đa được gom vào một mẻ (batch) để gửi vào prompt trích xuất của AI trong một lần gọi (mặc định: 4 tin/lô)."),
            ("pipeline.max_characters", "Giới hạn tối đa tổng số ký tự văn bản gửi sang mô hình AI trong một request, tránh tràn context window hoặc vượt hạn mức API."),
        ],
    },
    "providers.toml": {
        "title": "Cấu hình Kết nối & Xác thực Dịch vụ Ngoại vi (External Providers)",
        "summary": "Quản lý thông số kỹ thuật và biến môi trường xác thực cho các dịch vụ bên ngoài, bao gồm Telegram User Client (MTProto), Telegram Bot API và đường dẫn nhị phân/mô hình AI engine.",
        "parameters": [
            ("providers.telegram.api_id", "ID ứng dụng Telegram client (lấy từ my.telegram.org qua biến môi trường ${MTI_API_ID})."),
            ("providers.telegram.api_hash", "Chuỗi Hash bí mật của Telegram client (qua biến môi trường ${MTI_API_HASH})."),
            ("providers.telegram.session", "Chuỗi phiên đăng nhập (session string) của tài khoản User đọc tin tức (qua biến môi trường ${MTI_SOURCE_SESSION})."),
            ("providers.telegram.source_channel", "Tên username hoặc ID kênh Telegram nguồn cần lắng nghe (qua biến môi trường ${MTI_SOURCE_CHANNEL})."),
            ("providers.telegram.bot_token", "Token xác thực của Telegram Bot dùng để gửi báo cáo đầu ra (qua biến môi trường ${MTI_BOT_TOKEN})."),
            ("providers.telegram.destination_chat", "ID hoặc username nhóm chat/kênh Telegram nhận báo cáo và cảnh báo (qua biến môi trường ${MTI_DESTINATION_CHAT})."),
            ("providers.codex.binary", "Đường dẫn tới file thực thi nhị phân của Codex/LLM CLI runner (qua biến môi trường ${MTI_CODEX_BIN})."),
            ("providers.codex.model", "Tên mô hình AI được chỉ định sử dụng để phân tích tin tức (ví dụ: 'gpt-5.6-luna')."),
        ],
    },
    "mti_digest_rules.toml": {
        "title": "Bộ quy tắc nghiệp vụ An ninh mạng MTI (Cybersecurity Ruleset & Catalogs)",
        "summary": "Quy tắc nghiệp vụ an ninh mạng cho kênh MTI Security, chứa danh mục các thực thể/hãng công nghệ cần theo dõi (vendors, platforms, products), chính sách điểm CVSS, trọng số mức ưu tiên và các quy tắc phát hiện lỗ hổng/mã độc.",
        "parameters": [
            ("rules.priorities", "Bảng ánh xạ thang điểm số học cho từng mức độ ưu tiên: critical (100), high (80), medium (50), low (20)."),
            ("rules.evidence_policy.malware_novelty", "Chính sách yêu cầu bằng chứng đối với mã độc mới ('require-source-and-behavior' yêu cầu có nguồn tin cậy và mô tả hành vi)."),
            ("rules.numeric_ranges.cvss_min", "Dải giá trị điểm số đánh giá lỗ hổng CVSS hợp lệ (từ 0.0 đến 10.0)."),
            ("rules.catalogs.popular_products", "Danh mục thực thể các sản phẩm phần mềm, hệ điều hành phổ biến cần giám sát (Windows, Linux, iOS, Chrome...)."),
            ("rules.catalogs.enterprise_platforms", "Danh mục thực thể các nền tảng doanh nghiệp trọng yếu (Kubernetes, Docker, vSphere, Oracle, SQL Server...)."),
            ("rules.catalogs.technology_vendors", "Danh mục thực thể các hãng công nghệ lớn cần giám sát (Microsoft, Cisco, Oracle, Fortinet, Palo Alto, Google...)."),
            ("rules.catalogs.banking_technology", "Danh mục thực thể các giải pháp công nghệ ngân hàng lõi & thanh toán (SWIFT, ISO 20022, Temenos, Finacle, HSM...)."),
            ("rules.catalogs.asia_sea_countries", "Danh mục thực thể các quốc gia khu vực Châu Á - Đông Nam Á cần ưu tiên cảnh báo."),
            ("rules.catalogs.banking_targets", "Từ khoá thực thể mục tiêu ngân hàng, tổ chức tài chính."),
            ("rules.entries", "Danh sách các quy tắc phát hiện cụ thể (vulnerability-critical, vulnerability-high, popular-products, asia-malware...) kèm tiêu chí lọc."),
        ],
    },
    "sni_service_rules.toml": {
        "title": "Bộ quy tắc Chất lượng Dịch vụ Ngân hàng SNI (Banking Service Rules & Catalogs)",
        "summary": "Quy tắc giám sát chất lượng dịch vụ ngân hàng cho kênh SNI Service, chứa danh mục các dịch vụ ngân hàng số, kênh giao dịch và từ khóa phản ánh sự cố gián đoạn/khiếu nại của khách hàng.",
        "parameters": [
            ("rules.priorities", "Bảng ánh xạ thang điểm trọng số mức độ ưu tiên nghiệp vụ sự cố (critical, high, medium, low)."),
            ("rules.evidence_policy.service_evidence", "Chính sách yêu cầu bằng chứng sự cố dịch vụ ('require-user-complaint-and-timestamp')."),
            ("rules.numeric_ranges.cvss_min", "Dải giá trị điểm số hợp lệ."),
            ("rules.catalogs.banking_services", "Danh mục thực thể các sản phẩm/dịch vụ ngân hàng (Internet Banking, MB Bank App, Chuyển tiền 247, Thanh toán QR...)."),
            ("rules.catalogs.digital_channels", "Danh mục thực thể các kênh giao diện người dùng (Mobile App, Web Banking, ATM, POS, Tổng đài Hotline...)."),
            ("rules.catalogs.outage_terms", "Danh mục từ khóa biểu thị sự cố gián đoạn hệ thống (sập, lỗi hệ thống, không vào được, treo app, nghẽn mạng, timeout...)."),
            ("rules.catalogs.transaction_error_terms", "Danh mục từ khóa phản ánh lỗi giao dịch tài chính (lỗi giao dịch, kẹt tiền, trừ tiền không nhận được, lỗi OTP...)."),
            ("rules.catalogs.complaint_terms", "Danh mục từ khóa thể hiện khiếu nại, bức xúc của người dùng (khiếu nại, mất tiền, lừa đảo, hoàn tiền, tra soát...)."),
            ("rules.catalogs.sentiment_levels", "Thang đo mức độ phản ứng cảm xúc của khách hàng (rất gay gắt, khẩn cấp, thất vọng...)."),
            ("rules.entries", "Danh sách các quy tắc phân loại sự cố dịch vụ (service-outage-critical, transaction-failure-high...) dựa trên từ khoá tác động và dịch vụ ảnh hưởng."),
        ],
    },
    "resilience.toml": {
        "title": "Cấu hình Cơ chế Chịu lỗi & Thử lại (Fault Tolerance & Retry Policy)",
        "summary": "Thiết lập thời gian chờ tối đa và số lần thử lại tự động khi gọi AI CLI và gửi tin qua Telegram API, đảm bảo pipeline vận hành bền bỉ khi mạng chập chờn hoặc API bị chậm.",
        "parameters": [
            ("resilience.codex_timeout_seconds", "Thời gian tối đa (giây) chờ tiến trình AI CLI thực thi trước khi ngắt kết nối (mặc định: 600 giây = 10 phút)."),
            ("resilience.codex_max_attempts", "Số lần thử lại tối đa nếu tiến trình AI CLI gặp lỗi thoát hoặc timeout (mặc định: 1 lần)."),
            ("resilience.delivery_max_attempts", "Số lần thử lại tối đa khi gửi tin nhắn báo cáo qua Telegram API thất bại (mặc định: 3 lần)."),
            ("resilience.delivery_retry_delay_seconds", "Thời gian chờ (giây) giữa các lần thử lại gửi tin nhắn qua Telegram (mặc định: 2.0 giây)."),
        ],
    },
    "retention.toml": {
        "title": "Chính sách Lưu trữ & Dọn dẹp Dữ liệu (Data Retention Policy)",
        "summary": "Kiểm soát thời hạn lưu trữ các file báo cáo kết xuất và manifest kiểm toán trên máy chủ để tối ưu hóa không gian lưu trữ ổ cứng.",
        "parameters": [
            ("retention.report_days", "Số ngày tối đa lưu giữ các file báo cáo và manifest trong thư mục reports (mặc định: 30 ngày, các file cũ hơn sẽ được tự động dọn dẹp)."),
        ],
    },
    "incidents.toml": {
        "title": "Cấu hình Tương quan & Vòng đời Sự việc (Incident Tracking & Lifecycle)",
        "summary": "Quản lý cơ chế hợp nhất và theo dõi vòng đời sự việc an ninh mạng, cấu hình ngưỡng nhận dạng tương đồng, thời gian sống (TTL) của các chiến dịch tấn công và định nghĩa các sự kiện trọng yếu (Material Facts).",
        "parameters": [
            ("incidents.mode", "Chế độ hoạt động của module theo dõi sự việc ('shadow': ghi nhận và đánh giá song song vào DB mà không can thiệp xuất bản; 'active': bật đầy đủ cơ chế dedup/cập nhật sự việc)."),
            ("incidents.identity_threshold", "Ngưỡng tin cậy (0.0 - 1.0) để AI xác định hai tin nhắn khác nhau cùng mô tả một sự việc duy nhất (mặc định: 0.95)."),
            ("incidents.duplicate_threshold", "Ngưỡng tin cậy xác định tin tức trùng lặp hoàn toàn để loại bỏ khỏi thông báo (mặc định: 0.98)."),
            ("incidents.attack_ttl_days", "Thời gian theo dõi (ngày) đối với các sự việc dạng tấn công mạng cụ thể (mặc định: 90 ngày)."),
            ("incidents.campaign_ttl_days", "Thời gian theo dõi (ngày) đối với các chiến dịch tấn công kéo dài (mặc định: 180 ngày)."),
            ("incidents.generic_ttl_days", "Thời gian theo dõi mặc định cho các sự việc an ninh chung khác (mặc định: 30 ngày)."),
            ("incidents.authoritative_sources", "Danh sách các domain nguồn tin có thẩm quyền cao nhất được tin cậy tuyệt đối để xác thực sự việc (ví dụ: 'cisa.gov', 'cert.gov.vn')."),
            ("incidents.material_fact_types", "Danh sách các loại sự kiện trọng yếu kích hoạt việc cập nhật hồ sơ sự việc (public_poc, kev, active_exploitation, patch_workaround, rò rỉ dữ liệu...)."),
            ("incidents.entity_aliases", "Bảng từ điển đồng nghĩa của các thực thể nhóm tấn công hoặc mã độc để hợp nhất tên gọi (ví dụ: 'lockbit 3.0' = 'lockbit')."),
        ],
    },
}


def get_bundle_file_doc(name: str) -> dict[str, Any] | None:
    """Return the structured purpose and parameter breakdown for a bundle member."""
    return BUNDLE_DOCS.get(name)

_DEFAULT_STATE_ROOT = Path("/var/lib/mti-digest")
_STATE_DIR_ENV = "MTI_STATE_DIR"
_CONFIG_ENVIRONMENT_NAMES = (
    "MTI_API_ID",
    "MTI_API_HASH",
    "MTI_SOURCE_SESSION",
    "MTI_SOURCE_CHANNEL",
    "MTI_BOT_TOKEN",
    "MTI_DESTINATION_CHAT",
    "MTI_CODEX_BIN",
)


def bundle_file_path(config_path: Path, name: str) -> Path:
    """Resolve one bundle member relative to the entrypoint config."""
    return config_path.parent / name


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
    return tuple(name for name in BUNDLE_FILES if name in includes)


def declared_member(config_path: Path, name: str) -> Path:
    """Resolve one statically approved member that the entrypoint declares."""
    if name not in declared_members(config_path):
        raise ValueError("configuration member is not declared")
    target = bundle_file_path(config_path, name)
    if target.is_symlink() or target.parent != config_path.parent:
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
    raw = environ.get(_STATE_DIR_ENV, str(_DEFAULT_STATE_ROOT))
    return Path(raw) if raw.strip() else _DEFAULT_STATE_ROOT


def summarize_config(config_path: Path, environ: Mapping[str, str]) -> dict[str, str]:
    """Load the typed production config and return display-safe summary."""
    from mti_digest.configuration.loader import load_production_config

    config = load_production_config(config_path, environ)
    return {
        "mode": str(config.service.mode),
        "state_directory": str(config.runtime.state_directory),
        "incident_mode": str(config.incidents.mode),
    }
