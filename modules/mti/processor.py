# modules/mti/processor.py
import re
import time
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
            # Entity Resolution
            analysis['malware_names'] = normalize_entities(analysis.get('malware_names', []), 'malware')
            analysis['threat_actors'] = normalize_entities(analysis.get('threat_actors', []), 'threat_actor')
            
            # temporal & case_id
            window = get_temporal_window(time.time(), 'week')
            
            # Cải thiện fingerprint bằng cách thêm thực thể để tránh trùng lặp sai (như case Zealot vs Firefox)
            entities = sorted(analysis.get('affected_products', [])) + sorted(analysis.get('malware_names', []))
            entity_str = ",".join(entities) if entities else "na"
            
            fingerprint = f"{topic}|{analysis.get('cve_id', 'na')}|{entity_str}|{window}"
            analysis['_case_id'] = hashlib.md5(fingerprint.encode()).hexdigest()
            
        return analysis
