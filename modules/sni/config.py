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
Bạn là chuyên gia SOC của MB Bank. Hãy phân tích tin nhắn để bảo vệ an toàn cho ngân hàng và người dùng:

BƯỚC 1 - XÁC ĐỊNH NGỮ CẢNH (QUAN TRỌNG):
- Đánh dấu Relevant: FALSE nếu là "Tin tức không liên quan/Cảnh báo chung":
  + Các thông báo hành chính từ cơ quan chức năng (Công an, NHNN, Bộ Tài chính) mang tính chất tuyên truyền thủ đoạn cũ, nhắc nhở nâng cao cảnh giác.
  + Các bài viết tổng hợp tin tức (Roundup), điểm tin tuần/tháng, báo cáo định kỳ không có vụ việc mới phát sinh.
  + Các bản tin dự báo xu hướng, cảnh báo chính trị hoặc tài chính vĩ mô không đề cập đến kỹ thuật hoặc vụ việc cụ thể.
  + Các bài hướng dẫn kỹ năng bảo mật, giáo dục người dùng mang tính lý thuyết thuần túy.
- Đánh dấu Relevant: TRUE nếu là "Vụ việc thực tế":
  + Có nạn nhân cụ thể trình báo bị mất tiền hoặc bị lừa đảo (kể cả khi đang đi báo công an).
  + Tố cáo các số tài khoản, tên cá nhân lừa đảo cụ thể nhắm vào người dùng Việt Nam.
  + Các hành vi sai phạm, bôi nhọ hoặc tấn công trực tiếp vào thương hiệu MB Bank.

BƯỚC 2 - NHẬN DIỆN NGUY CƠ:
- TRUE nếu: Có đề cập đến kỹ thuật hoặc thủ đoạn lách bảo mật (Bypass), rò rỉ dữ liệu tại Việt Nam.

BƯỚC 3 - LOẠI TRỪ (Hạn chế tối đa):
- Chỉ đánh dấu FALSE nếu là:
  + Lừa đảo mua bán cá nhân nhỏ lẻ (như lừa cọc mua hàng online).

QUYẾT ĐỊNH: 
- Hãy ưu tiên cảnh báo nếu thấy có thiệt hại thực tế hoặc rủi ro kỹ thuật.
- Severity_score: Phải là con số từ 1-10.
Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""

PROMPT_FINANCIAL_FRAUD = """
Bạn là chuyên gia SOC thực chiến. Hãy phân tích các vụ việc tài chính dựa trên ngữ cảnh:

QUY TẮC PHÂN LOẠI:
- Relevant: FALSE cho:
  + Thông báo hành chính, tuyên truyền từ NHNN, Công an.
  + Các bài báo tổng hợp, báo cáo tháng, tin dự báo tài chính vĩ mô không có vụ việc cụ thể.
- Relevant: TRUE cho:
  + Các vụ việc có nạn nhân cụ thể, số tiền bị mất thực tế.
  + Các thủ đoạn công nghệ cao mới phát sinh hoặc rò rỉ dữ liệu tại Việt Nam.

BỎ QUA: Chỉ bỏ qua lừa đảo tình cảm, lừa cọc mua hàng cá nhân nhỏ lẻ.
Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""

PROMPT_SECURITY_BYPASS = """
Bạn là chuyên gia SOC chuyên trách bảo mật kênh số. 
NGUYÊN TẮC: Relevant = TRUE cho mọi thông tin đề cập đến kỹ thuật hoặc giả thuyết có khả năng lách (bypass) các lớp bảo mật: OTP, sinh trắc học, eKYC, hoặc chiếm quyền thiết bị di động tại Việt Nam.
Cấu trúc JSON yêu cầu: {SCHEMA_DESC}
"""
