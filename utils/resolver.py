import os
import json
import time
import datetime
import re

def levenshtein_similarity(s1, s2):
    """Tính độ tương đồng giữa 2 chuỗi (0.0 - 1.0)."""
    s1, s2 = s1.lower(), s2.lower()
    if len(s1) < len(s2):
        s1, s2 = s2, s1

    if len(s2) == 0:
        return 1.0 if len(s1) == 0 else 0.0

    previous_row = range(len(s2) + 1)
    for i, c1 in enumerate(s1):
        current_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = previous_row[j + 1] + 1
            deletions = current_row[j] + 1
            substitutions = previous_row[j] + (c1 != c2)
            current_row.append(min(insertions, deletions, substitutions))
        previous_row = current_row

    distance = previous_row[-1]
    return 1.0 - (distance / len(s1))

def get_temporal_window(timestamp, precision='week'):
    """Làm tròn timestamp về đơn vị thời gian (Tuần/Tháng)."""
    dt = datetime.datetime.fromtimestamp(timestamp)
    if precision == 'month':
        return dt.strftime("%Y_M%m")
    # Mặc định theo tuần: ISO year và ISO week number
    year, week, _ = dt.isocalendar()
    return f"{year}_W{week:02d}"

def clean_name(name):
    """Làm sạch tên thô để so khớp, chỉ xóa từ khóa nhiễu khi đứng độc lập (cách bởi khoảng trắng)."""
    if not name: return ""
    name = name.lower().strip()
    
    noise_keywords = [
        'malware', 'virus', 'trojan', 'rat', 'stealer', 'backdoor', 
        'ransomware', 'wiper', 'ngân hàng', 'bank', 'hacker group', 'apt'
    ]
    
    # Regex: Chỉ khớp nếu keyword đứng độc lập hoàn toàn (không dính gạch ngang hoặc chữ cái khác)
    for kw in noise_keywords:
        # (?<![\w\-]) : Phía trước không phải là ký tự chữ hoặc dấu gạch ngang
        # (?![\w\-])  : Phía sau không phải là ký tự chữ hoặc dấu gạch ngang
        pattern = r'(?i)(?<![\w\-])' + re.escape(kw) + r'(?![\w\-])'
        name = re.sub(pattern, '', name)
    
    # Xóa các ký tự đặc biệt (giữ lại gạch ngang trong tên) và khoảng trắng thừa
    name = re.sub(r'[^a-z0-9\s\-]', ' ', name)
    # Dọn dẹp khoảng trắng
    return ' '.join(name.split()).strip()

MASTER_LIST_PATH = os.path.join("data", "mti_master_list.json")

def load_master_list():
    if not os.path.exists(MASTER_LIST_PATH):
        os.makedirs("data", exist_ok=True)
        return {"malware": {}, "threat_actor": {}, "vendor": {}, "leaked_org": {}}
    try:
        with open(MASTER_LIST_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {"malware": {}, "threat_actor": {}, "vendor": {}, "leaked_org": {}}

def save_master_list(data):
    os.makedirs("data", exist_ok=True)
    with open(MASTER_LIST_PATH, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def normalize_entities(raw_names, entity_type):
    """
    Chuẩn hóa danh sách tên thực thể dựa trên Master List và Fuzzy Matching.
    """
    if not raw_names or not isinstance(raw_names, list):
        return []

    master_list = load_master_list()
    # entity_type must be in master_list keys
    if entity_type not in master_list:
        master_list[entity_type] = {}
    
    current_type_list = master_list[entity_type]
    resolved_names = set()
    updated = False

    for raw in raw_names:
        cleaned = clean_name(raw)
        if not cleaned: continue
        
        found = False
        # 1. Kiểm tra xem có phải là alias của một tên chuẩn đã biết không
        for canonical, aliases in current_type_list.items():
            if cleaned == clean_name(canonical) or cleaned in [clean_name(a) for a in aliases]:
                resolved_names.add(canonical)
                found = True
                break
        
        if found: continue

        # 2. Fuzzy Match với các canonical names hiện có
        best_match = None
        best_score = 0
        for canonical in current_type_list.keys():
            score = levenshtein_similarity(cleaned, clean_name(canonical))
            if score > best_score:
                best_score = score
                best_match = canonical
        
        if best_score >= 0.85:
            resolved_names.add(best_match)
            # Thêm vào alias để lần sau match nhanh hơn
            if raw not in current_type_list[best_match]:
                current_type_list[best_match].append(raw)
                updated = True
        else:
            # 3. Nếu không khớp, tạo thực thể chuẩn mới
            canonical_name = raw.strip() # Giữ nguyên format gốc làm tên chuẩn
            current_type_list[canonical_name] = []
            resolved_names.add(canonical_name)
            updated = True

    if updated:
        save_master_list(master_list)

    return sorted(list(resolved_names))
