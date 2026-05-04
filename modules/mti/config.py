# modules/mti/config.py

WATCHED_ENTITIES = """
DANH SÁCH ƯU TIÊN THEO DÕI (Priority List):
[A] Hạ tầng & Big Tech: Microsoft (Windows, Server), Google (Chrome, Android), Oracle, VMware, ESXi, SharePoint, Active Directory, Cisco, Fortinet, F5.
[B] Chuỗi cung ứng: npm, PyPI, GitHub, Docker, Checkmarx.
[C] Tài chính & Khu vực: MB Bank, Vietcombank, Techcombank, MoMo, ZaloPay, các đơn vị tài chính Việt Nam và Đông Nam Á.
"""

MALWARE_SCHEMA_DESC = "relevant (boolean), reason_skipped (string), malware_names (list of strings), threat_actors (list of strings), malware_type (string), severity_score (number), severity_reason (string)"
VULNERABILITY_SCHEMA_DESC = "relevant (boolean), reason_skipped (string), cve_id (string), cvss_score (number), affected_products (list of strings), is_exploited_in_wild (boolean), severity_score (number), severity_reason (string)"
DATA_LEAK_SCHEMA_DESC = "relevant (boolean), reason_skipped (string), leaked_org (string), threat_actors (list of strings), severity_score (number)"
PATCH_MANAGEMENT_SCHEMA_DESC = "relevant (boolean), reason_skipped (string), vendor (string), severity_score (number)"

# Schema chuẩn để Engine validate
MALWARE_SCHEMA = {
    "relevant": bool,
    "reason_skipped": str,
    "malware_names": list,
    "threat_actors": list,
    "malware_type": str,
    "severity_score": (int, float),
    "severity_reason": str
}

VULNERABILITY_SCHEMA = {
    "relevant": bool,
    "reason_skipped": str,
    "cve_id": str,
    "cvss_score": (int, float, type(None)),
    "affected_products": list,
    "is_exploited_in_wild": bool,
    "severity_score": (int, float),
    "severity_reason": str
}

DATA_LEAK_SCHEMA = {
    "relevant": bool,
    "reason_skipped": str,
    "leaked_org": str,
    "threat_actors": list,
    "severity_score": (int, float)
}

PATCH_MANAGEMENT_SCHEMA = {
    "relevant": bool,
    "reason_skipped": str,
    "vendor": str,
    "severity_score": (int, float)
}

PROMPT_MALWARE = """
Bạn là một chuyên gia phân tích các hoạt động thù địch và mã độc (Cyber Threat Intel). Hãy suy luận từng bước:

BƯỚC 1 - XÁC ĐỊNH NGỮ CẢNH (QUAN TRỌNG):
- Đánh dấu Relevant: FALSE cho các tin nhắn sau:
  + "Ransomware Victim Posting / Leak News": Các bài đăng liệt kê danh sách nạn nhân, rao bán dữ liệu rò rỉ mà không có phân tích kỹ thuật.
  + "Tin tức tổng hợp / Báo cáo định kỳ": Các bài tổng hợp tin tức (Roundup), báo cáo tháng/quý, tin tóm tắt không có vụ việc mới cụ thể.
  + "Dự báo & Chính trị": Các bản tin dự báo xu hướng, cảnh báo chính trị/tài chính vĩ mô không đề cập đến kỹ thuật tấn công hoặc mã độc cụ thể.
  + Lý do: Các tin này không mang lại giá trị phòng thủ chủ động lập tức.

BƯỚC 2 - XÁC ĐỊNH ĐỐI TƯỢNG TẤN CÔNG (Nếu vượt qua bước 1):
- Tin nhắn có đề cập đến các nhóm hacker (APT), mã độc tống tiền (Ransomware), hoặc các công cụ tấn công mạng không?
- Mục tiêu tấn công có thuộc hạ tầng quan trọng [A], chuỗi cung ứng [B], hoặc ngành tài chính [C] không?
- NGUYÊN TẮC: Mọi chiến dịch APT nhắm vào các tổ chức tài chính hoặc hạ tầng công nghệ phổ biến (Windows, Linux, macOS) đều là Relevant: TRUE.

BƯỚC 3 - ĐÁNH GIÁ TÍNH CHẤT:
- Đây là một kỹ thuật tấn công mới hay chỉ là tin cũ?
- NGUYÊN TẮC: Thà báo nhầm còn hơn bỏ sót các kỹ thuật thù địch có khả năng đe dọa người dùng MB.

BƯỚC 4 - ĐIỀN THÔNG TIN JSON (BẮT BUỘC):
- `relevant`: TRUE/FALSE.
- `severity_score`: Phải là con số từ 1-10.
- `severity_reason`: Viết lý do ngắn gọn vì sao bạn chấm điểm như vậy.
- TUYỆT ĐỐI không để giá trị null vào trường điểm số.

Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
{WATCHED_ENTITIES}
"""

PROMPT_VULNERABILITY = """
Bạn là một chuyên gia phân tích lỗ hổng bảo mật. Hãy thực hiện suy luận từng bước:

BƯỚC 1 - KIỂM TRA SẢN PHẨM:
- Sản phẩm bị ảnh hưởng có phổ biến không? (Ví dụ: Firefox, Chrome, Windows, hoặc thiết bị mạng Cisco, Fortinet).
- NẾU là sản phẩm lạ, ít người dùng tại Việt Nam -> Relevant: FALSE.

BƯỚC 2 - KIỂM TRA MỨC ĐỘ NGUY HIỂM:
- Lỗ hổng có bị khai thác thực tế (Actively Exploited) hoặc là Zero-day không?
- Có mã CVE cụ thể không?
- NGUYÊN TẮC: Lỗ hổng cho phép thực thi mã từ xa (RCE) trên trình duyệt hoặc hệ điều hành luôn là Relevant: TRUE.

BƯỚC 3 - ĐIỀN THÔNG TIN JSON (BẮT BUỘC):
- `relevant`: TRUE/FALSE.
- `severity_score`: Phải là con số từ 1-10. RCE/Zero-day: 9-10. Lỗ hổng phổ biến khác: 7-8. 
- TUYỆT ĐỐI không để giá trị null, N/A hoặc None vào các trường điểm số.

Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
{WATCHED_ENTITIES}
"""

PROMPT_DATA_LEAK = """
Bạn là chuyên gia OSINT về lộ lọt dữ liệu. Hãy suy luận:
- Relevant: FALSE cho các tin rao bán dữ liệu nhỏ lẻ hoặc danh sách nạn nhân từ các nhóm ransomware (Victim Posting).
- Relevant: TRUE nếu: Rò rỉ thông tin khách hàng, database, hoặc mã nguồn của các tổ chức tài chính [C] hoặc hạ tầng [A].
- Relevant: TRUE nếu: Quy mô rò rỉ lớn (> 10,000 bản ghi) tại Việt Nam.
- YÊU CẦU: `severity_score` phải là con số từ 1-10.

Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""

PROMPT_PATCH_MANAGEMENT = """
Bạn là chuyên gia quản lý bản vá. 
- TRUE nếu: Có bản vá khẩn cấp cho các sản phẩm trong danh sách ưu tiên [A], [B] để sửa lỗi đang bị khai thác.
- YÊU CẦU: `severity_score` phải là con số từ 1-10.

Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""
