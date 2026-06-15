# FEW-SHOT EXAMPLES FOR MB SOC ANALYSIS

# --- SNI (Service Intelligence) ---

EXAMPLE_SNI_NEGATIVE_1 = {
    "text": "Tài khoản 1089112000 của Phạm Minh Tuấn Khang tại MB Bank bị cảnh báo lừa đảo mua hàng chuột trên Checkscam với bằng chứng và nhiều lượt tìm kiếm cảnh báo.",
    "analysis": {
        "relevant": False,
        "reason_skipped": "Tố cáo lừa đảo cá nhân/Số tài khoản cá nhân - Không phải lỗi hệ thống hoặc rủi ro uy tín MB.",
        "main_topic": "Khiếu nại & Tố cáo",
        "sub_topic": "Tố cáo số tài khoản MB lừa đảo",
        "affected_entities": ["MB Bank", "Phạm Minh Tuấn Khang"],
        "severity_score": 2,
        "severity_reason": "Vụ việc cá nhân nhỏ lẻ trên web checkscam."
    }
}

EXAMPLE_SNI_NEGATIVE_2 = {
    "text": "Cảnh báo chiêu trò mạo danh nhân viên nhà mạng để lừa đảo qua việc yêu cầu chuẩn hóa thông tin SIM, chiếm đoạt tài sản bằng cách lấy mã OTP và rút tiền từ tài khoản ngân hàng. Khuyến cáo không nhấn link lạ.",
    "analysis": {
        "relevant": False,
        "reason_skipped": "Cảnh báo kiến thức chung từ cơ quan chức năng, không có vụ việc cụ thể đang diễn ra nhắm vào MB.",
        "main_topic": "Lừa đảo & Tội phạm công nghệ cao",
        "sub_topic": "Thủ đoạn Sim Swap/Lách OTP",
        "affected_entities": ["Nhà mạng", "Ngân hàng"],
        "severity_score": 3,
        "severity_reason": "Thông tin tuyên truyền giáo dục người dùng."
    }
}

EXAMPLE_SNI_POSITIVE_1 = {
    "text": "Người dùng thẻ Visa bị mất 20 triệu đồng qua 10 giao dịch không rõ nguyên nhân, nghi ngờ bị hack thẻ sau khi cung cấp số thẻ cho dịch vụ đặt phòng. Ngân hàng đang tra soát.",
    "analysis": {
        "relevant": True,
        "main_topic": "An ninh dữ liệu & Bảo mật",
        "sub_topic": "Rò rỉ dữ liệu tài chính/thẻ tín dụng",
        "affected_entities": ["MB Bank", "Visa"],
        "sentiment": "Negative",
        "is_attack_on_mb": True,
        "severity_score": 7,
        "severity_reason": "Nạn nhân mất tiền thật, nghi ngờ lỗi hạ tầng thẻ hoặc rò rỉ dữ liệu nghiêm trọng."
    }
}

# --- MTI (Threat Intelligence) ---

EXAMPLE_MTI_POSITIVE_CVE = {
    "text": "CVE-2024-3400: Lỗ hổng RCE cực kỳ nghiêm trọng trong Palo Alto Networks GlobalProtect đang bị khai thác trong thực tế bởi các nhóm hacker APT nhắm vào hạ tầng chính phủ.",
    "analysis": {
        "relevant": True,
        "cve_id": "CVE-2024-3400",
        "cvss_score": 10.0,
        "affected_products": ["Palo Alto Networks GlobalProtect"],
        "is_exploited_in_wild": True,
        "severity_score": 10,
        "severity_reason": "Lỗ hổng RCE hạ tầng mạng đang bị khai thác thực tế (Actively Exploited)."
    }
}

EXAMPLE_MTI_NEGATIVE_NEWS = {
    "text": "Ransomware groups operations: Nhóm RansomHub vừa liệt kê danh sách 5 nạn nhân mới tại Brazil, bao gồm các công ty vận tải và y tế địa phương.",
    "analysis": {
        "relevant": False,
        "reason_skipped": "Nạn nhân không thuộc danh sách ưu tiên theo dõi [A, B, C] và không nằm trong khu vực ảnh hưởng đến MB.",
        "severity_score": 2
    }
}
