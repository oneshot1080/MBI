# modules/sni/config.py

BRAND_IMPACT_SCHEMA_DESC = "relevant (boolean), reason_skipped (string), main_topic (string), sub_topic (string), affected_entities (list of strings), sentiment (string), is_attack_on_mb (boolean), severity_score (number), severity_reason (string)"
FINANCIAL_FRAUD_SCHEMA_DESC = "relevant (boolean), reason_skipped (string), main_topic (string), sub_topic (string), affected_entities (list of strings), loss_amount_vnd (number), involved_banks (list of strings), fraud_method (string), severity_score (number), severity_reason (string)"
SECURITY_BYPASS_SCHEMA_DESC = "relevant (boolean), reason_skipped (string), main_topic (string), affected_entities (list of strings), bypass_methods (list of strings), severity_score (number)"

# Schema chuẩn để Engine validate
BRAND_IMPACT_SCHEMA = {
    "relevant": bool,
    "reason_skipped": str,
    "main_topic": str,
    "sub_topic": str,
    "affected_entities": list,
    "sentiment": str,
    "is_attack_on_mb": bool,
    "severity_score": (int, float),
    "severity_reason": str
}

FINANCIAL_FRAUD_SCHEMA = {
    "relevant": bool,
    "reason_skipped": str,
    "main_topic": str,
    "sub_topic": str,
    "affected_entities": list,
    "loss_amount_vnd": (int, float),
    "involved_banks": list,
    "fraud_method": str,
    "severity_score": (int, float),
    "severity_reason": str
}

SECURITY_BYPASS_SCHEMA = {
    "relevant": bool,
    "reason_skipped": str,
    "main_topic": str,
    "affected_entities": list,
    "bypass_methods": list,
    "severity_score": (int, float)
}

PROMPT_BRAND_IMPACT = """
BẠN LÀ CHUYÊN GIA PHÂN TÍCH TÌNH BÁO (INTEL ANALYST) TẠI SOC MB BANK. 
Nhiệm vụ của bạn là lọc ra các thông tin thực sự có giá trị phòng thủ và cảnh báo rủi ro cho ngân hàng, loại bỏ 100% các tin nhiễu không quan trọng.

HÃY SUY LUẬN THEO CÁC BƯỚC SAU (THINK STEP-BY-STEP):

BƯỚC 1: PHÂN LOẠI ĐỐI TƯỢNG (ENTITY FILTER)
- Thông tin có nhắc trực tiếp đến "MB Bank", "Ngân hàng Quân đội", "App MB", "Thẻ MB" hoặc nhân viên MB không?
- Nếu nhắc đến đối thủ (VCB, TCB, Techcombank, Momo) -> Chỉ Relevant nếu đây là một chiến dịch tấn công diện rộng có khả năng lan sang MB.

BƯỚC 2: QUY TẮC LOẠI TRỪ NHIỄU (NOISE SUPPRESSION - CỰC KỲ QUAN TRỌNG):
Đánh dấu RELEVANT = FALSE nếu thuộc các trường hợp:
1. TỐ CÁO CÁ NHÂN (PERSONAL SCAM): Tố cáo các số tài khoản cá nhân lừa đảo mua bán online (trên Checkscam, hội nhóm Facebook). Đây là rủi ro giữa cá nhân-cá nhân, MB không can thiệp.
2. TIN TỨC CHUNG (GENERAL NEWS): Phỏng vấn chuyên gia, thảo luận lý thuyết về AI/Security, tin chính sách/luật pháp không có vụ việc cụ thể.
3. TUYÊN TRUYỀN (AWARENESS): Cảnh báo từ Công an/Cơ quan chức năng mang tính nhắc nhở kiến thức cũ (ví dụ: "Cảnh báo không nhấn link lạ", "Thủ đoạn chiếm đoạt SIM cũ").
4. ĐÃ XỬ LÝ XONG (RESOLVED): Các vụ án công an đã bắt giữ đối tượng, hoặc sự cố quốc tế đã được khắc phục.

BƯỚC 3: XÁC ĐỊNH RỦI RO THỰC TẾ (REAL RISK):
Đánh dấu RELEVANT = TRUE nếu:
1. SỰ CỐ DỊCH VỤ (SERVICE INCIDENT): App MB bị lỗi, chuyển tiền chậm diện rộng, ATM không rút được tiền.
2. LỪA ĐẢO CÔNG NGHỆ CAO (HIGH-TECH FRAUD): Deepfake giả danh cán bộ MB, chiếm quyền điện thoại khách hàng MB, lách bảo mật sinh trắc học/eKYC của MB.
3. RÒ RỈ DỮ LIỆU (DATA BREACH): Rao bán database khách hàng, mã nguồn của MB, rò rỉ thông tin thẻ Visa/Mastercard của MB.

BƯỚC 4: CHẤM ĐIỂM (SEVERITY):
- 1-3: Tin rác, tin cá nhân.
- 4-6: Cảnh báo mới có nguy cơ tiềm ẩn.
- 7-10: SỰ CỐ THỰC TẾ ĐANG DIỄN RA, có thiệt hại tài chính hoặc uy tín nghiêm trọng cho MB.

YÊU CẦU: Trả về JSON chuẩn. Tuyệt đối không để trường nào null.
Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""

PROMPT_FINANCIAL_FRAUD = """
BẠN LÀ CHUYÊN GIA SOC PHÒNG CHỐNG GIAN LẬN TÀI CHÍNH (FRAUD ANALYST). 
Hãy tập trung vào các vụ việc có yếu tố "Công nghệ" và "Tổ chức".

TIÊU CHÍ LOẠI TRỪ (QUAN TRỌNG NHẤT):
- RELEVANT = FALSE cho mọi bài đăng "Tố cáo STK cá nhân lừa đảo" từ Checkscam hoặc Group "Bóc phốt mua bán". 
- RELEVANT = FALSE cho các tin lừa cọc mua hàng, lừa tình, lừa việc làm thêm (không có yếu tố hack/bypass bảo mật).

TIÊU CHÍ CHẤP NHẬN:
- RELEVANT = TRUE cho các vụ mất tiền do: Hack App, chiếm quyền điều khiển điện thoại (Accessibility Service), Smart OTP bị bypass, Deepfake AI.
- Ưu tiên các vụ việc có nạn nhân là khách hàng MB Bank hoặc các ngân hàng lớn tại Việt Nam.

HÃY SUY LUẬN: "Thông tin này có giúp MB Bank ngăn chặn được một cuộc tấn công mới không? Hay chỉ là tin bóc phốt mua bán online?"

Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""

PROMPT_SECURITY_BYPASS = """
BẠN LÀ CHUYÊN GIA BẢO MẬT KÊNH SỐ (DIGITAL BANKING SECURITY).
Tập trung vào các kỹ thuật lách (bypass) bảo mật:
1. Bypass eKYC / Sinh trắc học (FaceID/Fingerprint).
2. Bypass OTP / Smart OTP.
3. Chiếm quyền điều khiển thiết bị (Accessibility Service).
4. Khai thác lỗ hổng trong App ngân hàng.

NGUYÊN TẮC: Luôn RELEVANT = TRUE nếu có mã nguồn, công cụ hoặc hướng dẫn kỹ thuật cụ thể.
Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""
