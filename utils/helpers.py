import hashlib
import json
import time
import re
from datetime import datetime

def normalize_string(s):
    """Chuẩn hóa chuỗi: xóa rác, lowercase, trim."""
    if not s:
        return "unknown"
    # Xóa ký tự đặc biệt, chỉ giữ chữ và số
    s = re.sub(r'[^a-zA-Z0-9\s]', '', str(s))
    # Lowercase và trim khoảng trắng thừa
    return " ".join(s.lower().split())

def normalize_text_for_hashing(text):
    """
    Chuẩn hóa văn bản để tạo hash nội dung (structural deduplication).
    Loại bỏ link, emoji, hashtag, và khoảng trắng thừa.
    """
    if not text:
        return ""
    # Lowercase
    text = text.lower()
    # Loại bỏ URLs
    text = re.sub(r'https?://\S+', '', text)
    # Loại bỏ Hashtags
    text = re.sub(r'#\S+', '', text)
    # Loại bỏ Emojis và ký tự đặc biệt (chỉ giữ chữ và số)
    text = re.sub(r'[^\w\s]', '', text)
    # Loại bỏ khoảng trắng thừa
    return "".join(text.split())

def generate_case_id(main_topic, sub_topic, entities):
    """
    Tạo một UID duy nhất dựa trên nội dung bản tin.
    Đảm bảo tính deterministic (cùng nội dung -> cùng ID).
    """
    # Chuẩn hóa entities: sắp xếp và viết thường
    ent_str = "|".join(sorted([str(e).lower().strip() for e in entities]))
    raw_str = f"{main_topic.lower()}|{sub_topic.lower()}|{ent_str}"
    return hashlib.md5(raw_str.encode()).hexdigest()

def generate_robust_case_id(analysis, module_type):
    """
    Tạo Case ID bền bỉ, chống trùng lặp theo tuần.
    Dựa trên các thực thể quan trọng nhất đã được trích xuất.
    """
    main = str(analysis.get('main_topic', 'na')).lower().strip()
    sub = str(analysis.get('sub_topic', 'na')).lower().strip()
    
    # Tập hợp các thực thể định danh (Contextual Entities)
    entities = []
    # Các key quan trọng có tính định danh cao
    id_keys = [
        'malware_names', 'affected_products', 'affected_entities', 
        'leaked_org', 'cve_id', 'involved_banks', 'fraud_type'
    ]
    
    for key in id_keys:
        val = analysis.get(key)
        if isinstance(val, list):
            entities.extend([str(i).lower().strip() for i in val])
        elif val:
            entities.append(str(val).lower().strip())
    
    # Lấy các thực thể duy nhất và sắp xếp để hash ổn định
    ent_str = "|".join(sorted(list(set(filter(None, entities))))) if entities else "na"
    
    # Lấy tuần hiện tại (Windowing) để cho phép tin tức quay lại sau 1 tuần
    from utils.resolver import get_temporal_window
    week_str = get_temporal_window(time.time(), 'week')
    
    raw_str = f"{module_type}|{main}|{sub}|{ent_str}|{week_str}"
    return hashlib.md5(raw_str.encode()).hexdigest()

def format_simple_alert(analysis):
    """Định dạng cảnh báo súc tích theo kiểu Card cho Telegram."""
    
    main_topic = analysis.get("main_topic", "Cảnh báo An ninh")
    sub_topic = analysis.get("sub_topic", "")
    score = analysis.get("severity_score", 0)
    reason = analysis.get("severity_reason", "N/A")
    
    # Header với màu sắc dựa trên điểm số
    icon = "🔴" if score >= 8 else "🟡" if score >= 6 else "⚪"
    header = f"{icon} <b>[{main_topic.upper()}]</b>\n"
    if sub_topic:
        header += f"🔹 <i>{sub_topic}</i>\n"
    header += "⎯" * 15 + "\n"

    content = ""
    
    # 1. Malware / APT
    if "malware_names" in analysis:
        names = ", ".join(analysis.get("malware_names", []))
        actors = ", ".join(analysis.get("threat_actors", []))
        content += f"🦠 <b>Mã độc:</b> {names or 'Chưa rõ'}\n"
        if actors: content += f"🎭 <b>Nhóm tin tặc:</b> {actors}\n"

    # 2. Vulnerability / KEV
    elif "cve_id" in analysis:
        cve = analysis.get("cve_id", "N/A")
        products = ", ".join(analysis.get("affected_products", []))
        is_kev = "CÓ (Đang bị khai thác)" if analysis.get("is_exploited_in_wild") else "Chưa ghi nhận"
        content += f"🛡️ <b>Lỗ hổng:</b> {cve}\n"
        content += f"📦 <b>Sản phẩm:</b> {products}\n"
        content += f"⚠️ <b>Khai thác thực tế:</b> {is_kev}\n"

    # 3. Data Leak
    elif "leaked_org" in analysis:
        org = analysis.get("leaked_org", "N/A")
        content += f"🗄️ <b>Tổ chức bị lộ:</b> {org}\n"

    # 4. SNI / Brand Impact
    elif "sentiment" in analysis:
        entities = ", ".join(analysis.get("affected_entities", []))
        content += f"🏢 <b>Bên liên quan:</b> {entities}\n"
        content += f"🎭 <b>Sắc thái:</b> {analysis.get('sentiment', 'N/A')}\n"

    # 5. SNI / Fraud
    elif "loss_amount_vnd" in analysis:
        amount = analysis.get("loss_amount_vnd", 0)
        amount_str = f"{amount:,.0f} VNĐ" if amount > 0 else "Chưa rõ"
        involved_banks = analysis.get('involved_banks', [])
        banks_str = ", ".join(involved_banks) if isinstance(involved_banks, list) else str(involved_banks)
        content += f"💸 <b>Thiệt hại:</b> {amount_str}\n"
        content += f"🏦 <b>Ngân hàng:</b> {banks_str}\n"

    # Phần chung: Score & Reason
    footer = f"\n📊 <b>Độ nghiêm trọng:</b> {score}/10\n"
    footer += f"📝 <b>Lý do:</b> {reason}\n"
    
    return header + content + footer
