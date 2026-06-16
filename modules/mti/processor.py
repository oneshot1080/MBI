# modules/mti/processor.py
import re
import time
import json
import hashlib
from core.base_processor import BaseProcessor
from modules.mti.config import (
    WATCHED_ENTITIES,
    PROMPT_MALWARE, PROMPT_VULNERABILITY, PROMPT_DATA_LEAK, PROMPT_PATCH_MANAGEMENT,
    MALWARE_SCHEMA, VULNERABILITY_SCHEMA, DATA_LEAK_SCHEMA, PATCH_MANAGEMENT_SCHEMA,
    MALWARE_SCHEMA_DESC, VULNERABILITY_SCHEMA_DESC, DATA_LEAK_SCHEMA_DESC, PATCH_MANAGEMENT_SCHEMA_DESC
)
from utils.resolver import normalize_entities, get_temporal_window

class MTIProcessor(BaseProcessor):
    def __init__(self):
        super().__init__("MTI")
        self.watched_keywords = self._load_watched_keywords()

    def _load_watched_keywords(self):
        """Tải danh sách keyword từ vendor trong master list"""
        try:
            with open("data/mti_master_list.json", "r", encoding="utf-8") as f:
                master_list = json.load(f)
                vendors = master_list.get("vendor", {})
                keywords = set()
                for v_name, aliases in vendors.items():
                    keywords.add(v_name.lower())
                    for alias in aliases:
                        keywords.add(alias.lower())
                return keywords
        except Exception as e:
            self.logger.error(f"Không thể tải watched keywords: {e}")
            return set()

    def _classify_topic(self, text):
        text_lower = text.lower()
        malware_keywords = ['malware', 'virus', 'ransomware', 'mã độc']
        vuln_keywords = ['vulnerability', 'cve', 'exploit', 'lỗ hổng']
        leak_keywords = ['leak', 'breach', 'rò rỉ', 'lộ lọt']
        patch_keywords = ['patch', 'update', 'bản vá']
        
        scores = {
            'malware': sum(1 for kw in malware_keywords if kw in text_lower),
            'vulnerability': sum(1 for kw in vuln_keywords if kw in text_lower),
            'data_leak': sum(1 for kw in leak_keywords if kw in text_lower),
            'patch_management': sum(1 for kw in patch_keywords if kw in text_lower)
        }
        return max(scores, key=scores.get)

    async def run(self, text):
        topic = self._classify_topic(text)
        self.logger.info(f"Phân loại tin MTI: {topic.upper()}")

        # Pre-filter: Kiểm tra nếu khớp với sản phẩm doanh nghiệp đang theo dõi
        text_lower = text.lower()
        priority_match = None
        for kw in self.watched_keywords:
            if re.search(rf"\b{re.escape(kw)}\b", text_lower):
                priority_match = kw
                break

        if topic == 'vulnerability':
            prompt = PROMPT_VULNERABILITY
            schema_desc = VULNERABILITY_SCHEMA_DESC
            schema = VULNERABILITY_SCHEMA
        elif topic == 'data_leak':
            prompt = PROMPT_DATA_LEAK
            schema_desc = DATA_LEAK_SCHEMA_DESC
            schema = DATA_LEAK_SCHEMA
        elif topic == 'patch_management':
            prompt = PROMPT_PATCH_MANAGEMENT
            schema_desc = PATCH_MANAGEMENT_SCHEMA_DESC
            schema = PATCH_MANAGEMENT_SCHEMA
        else:
            prompt = PROMPT_MALWARE
            schema_desc = MALWARE_SCHEMA_DESC
            schema = MALWARE_SCHEMA

        analysis = await self.run_analysis(text, system_prompt=prompt, schema_desc=schema_desc, expected_schema=schema)
        if analysis:
            # Cộng thêm điểm nếu khớp với sản phẩm ưu tiên
            if priority_match and analysis.get('relevant'):
                old_score = analysis.get('severity_score', 0)
                new_score = min(10, old_score + 1)
                analysis['severity_score'] = new_score
                boost_msg = f"[Priority Boost: {priority_match}]"
                analysis['severity_reason'] = f"{boost_msg} {analysis.get('severity_reason', '')}".strip()
                self.logger.info(f"Ưu tiên tin nhắn do khớp keyword '{priority_match}': {old_score} -> {new_score}")

            # Entity Resolution
            analysis['malware_names'] = normalize_entities(analysis.get('malware_names', []), 'malware')
            analysis['threat_actors'] = normalize_entities(analysis.get('threat_actors', []), 'threat_actor')
            
            # Generate Robust Case ID for deduplication
            from utils.helpers import generate_robust_case_id
            analysis['_case_id'] = generate_robust_case_id(analysis, 'mti')
            
        return analysis
