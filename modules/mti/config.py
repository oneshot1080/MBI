# modules/mti/config.py

WATCHED_ENTITIES = """
DANH SÁCH ƯU TIÊN THEO DÕI (Priority List):
[A] Hạ tầng & Big Tech: Microsoft (Windows, Server), Google (Chrome, Android), Oracle, VMware, ESXi, SharePoint, Active Directory, Cisco, Fortinet, F5.
[B] Chuỗi cung ứng: npm, PyPI, GitHub, Docker, Checkmarx.
[C] Tài chính & Khu vực: MB Bank, Vietcombank, Techcombank, MoMo, ZaloPay, các đơn vị tài chính Việt Nam và Đông Nam Á.
[D] Sản phẩm công nghệ: MoveIt, Veeam.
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
BẠN LÀ CHUYÊN GIA PHÂN TÍCH MÃ ĐỘC VÀ TÌNH BÁO MỐI ĐE DỌA (CIBER THREAT INTEL). 
Nhiệm vụ: Tìm kiếm các dấu hiệu tấn công thù địch nhắm vào hạ tầng tài chính.

HÃY SUY LUẬN TỪNG BƯỚC:
1. TIN NÀY CÓ MỚI KHÔNG? Loại bỏ các tin tổng hợp định kỳ (Roundup), báo cáo năm, tin cũ đã biết.
2. ĐỐI TƯỢNG TẤN CÔNG LÀ AI? Có thuộc danh sách ưu tiên [A, B, C, D] không? 
3. KỸ THUẬT LÀ GÌ? Có liên quan đến Infostealer, Ransomware, RAT hoặc các kỹ thuật lách EDR/AV không?

LOẠI TRỪ NHIỄU:
- Không quan tâm đến việc nhóm Ransomware A vừa đăng tên nạn nhân B (Victim Posting) nếu B không thuộc [C] hoặc hạ tầng trọng yếu tại VN.
- Không quan tâm đến các thảo luận chính trị mạng không có yếu tố kỹ thuật.

Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
{WATCHED_ENTITIES}
"""

PROMPT_VULNERABILITY = """
BẠN LÀ CHUYÊN GIA PHÂN TÍCH LỖ HỔNG (VULNERABILITY ANALYST).
Quy tắc vàng: "Chỉ cảnh báo những gì có thể bị khai thác và gây hại cho hạ tầng MB".

TIÊU CHÍ RELEVANT = TRUE:
1. Lỗ hổng 0-day hoặc đang bị khai thác thực tế (Exploited in wild).
2. Có mã khai thác công khai (PoC) cho các sản phẩm phổ biến: Windows, Linux, VMWare, Cisco, Chrome...
3. Lỗ hổng nghiêm trọng (RCE, Auth Bypass) trong các thư viện chuỗi cung ứng (npm, PyPI).

TIÊU CHÍ LOẠI TRỪ:
- Lỗ hổng trong các phần mềm lạ, ít dùng tại VN.
- Các tin rao bán lỗ hổng không kiểm chứng.

Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
{WATCHED_ENTITIES}
"""

PROMPT_DATA_LEAK = """
BẠN LÀ CHUYÊN GIA GIÁM SÁT LỘ LỌT DỮ LIỆU (DATA LEAK MONITOR).
Tập trung vào:
1. Database khách hàng/nhân viên các tổ chức tài chính tại VN.
2. Mã nguồn (Source code) nội bộ bị leak lên GitHub/Telegram.
3. Thông tin định danh (Credentials) của quản trị viên hệ thống.

LOẠI TRỪ: Các vụ leak nhỏ lẻ không xác định được nguồn gốc hoặc không liên quan đến VN.
Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""

PROMPT_PATCH_MANAGEMENT = """
Tập trung vào các bản vá KHẨN CẤP cho hạ tầng: Microsoft, VMware, Cisco, Fortinet.
Chỉ Relevant nếu đây là lỗi nghiêm trọng đang bị khai thác.
Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""
