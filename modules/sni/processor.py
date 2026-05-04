# modules/sni/processor.py
import json
from core.base_processor import BaseProcessor
from modules.sni.config import (
    PROMPT_BRAND_IMPACT, PROMPT_SECURITY_BYPASS, PROMPT_FINANCIAL_FRAUD,
    BRAND_IMPACT_SCHEMA, SECURITY_BYPASS_SCHEMA, FINANCIAL_FRAUD_SCHEMA,
    BRAND_IMPACT_SCHEMA_DESC, SECURITY_BYPASS_SCHEMA_DESC, FINANCIAL_FRAUD_SCHEMA_DESC
)

class SNIProcessor(BaseProcessor):
    def __init__(self):
        super().__init__("SNI")

    def _classify_topic(self, text):
        text_lower = text.lower()
        brand_keywords = ['phốt', 'lừa đảo', 'mb bank', 'ngân hàng quân đội', 'tiêu cực', 'bôi nhọ', 'tham nhũng']
        bypass_keywords = ['otp', 'sinh trắc học', 'khuôn mặt', 'faceid', 'bypass', 'lách bảo mật']
        fraud_keywords = ['mất tiền', 'chiếm đoạt', 'banking', 'triệu đồng', 'tỷ đồng']
        
        scores = {
            'brand_impact': sum(1 for kw in brand_keywords if kw in text_lower),
            'security_bypass': sum(1 for kw in bypass_keywords if kw in text_lower),
            'financial_fraud': sum(1 for kw in fraud_keywords if kw in text_lower)
        }
        return max(scores, key=scores.get)

    async def run(self, text):
        topic = self._classify_topic(text)
        self.logger.info(f"Phân loại tin SNI: {topic.upper()}")

        if topic == 'security_bypass':
            prompt = PROMPT_SECURITY_BYPASS
            schema_desc = SECURITY_BYPASS_SCHEMA_DESC
            schema = SECURITY_BYPASS_SCHEMA
        elif topic == 'financial_fraud':
            prompt = PROMPT_FINANCIAL_FRAUD
            schema_desc = FINANCIAL_FRAUD_SCHEMA_DESC
            schema = FINANCIAL_FRAUD_SCHEMA
        else:
            prompt = PROMPT_BRAND_IMPACT
            schema_desc = BRAND_IMPACT_SCHEMA_DESC
            schema = BRAND_IMPACT_SCHEMA

        analysis = await self.run_analysis(text, system_prompt=prompt, schema_desc=schema_desc, expected_schema=schema)
        if analysis:
            from utils.helpers import generate_robust_case_id
            analysis['_case_id'] = generate_robust_case_id(analysis, 'sni')
            
        return analysis
