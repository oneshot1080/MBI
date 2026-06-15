import json
import time
import asyncio
import os
import re
import hashlib
import aiofiles
import collections
from core.config_loader import load_config, save_config
from core.llm_engine import analyze_message
from utils.helpers import generate_case_id, normalize_text_for_hashing
from utils.logger import get_logger

class BaseProcessor:
    def __init__(self, module_name):
        self.module_name = module_name.lower()
        self.logger = get_logger(f"modules.{self.module_name}")
        self.config = load_config()
        self.max_cache_size = 10000
        self.processed_uids = collections.OrderedDict()  # Context Hash Cache
        self.content_hashes = collections.OrderedDict() # Structural Hash Cache (RAM only)
        if not os.path.exists("logs"):
            os.makedirs("logs")
        self._load_processed_uids()

    def _load_processed_uids(self):
        """Nạp danh sách case_id đã xử lý từ file log vào RAM."""
        filepath = os.path.join("logs", f"{self.module_name}_notified_log.jsonl")
        if not os.path.exists(filepath):
            return
            
        try:
            uids = []
            if os.path.exists(filepath):
                with open(filepath, "r", encoding='utf-8') as f:
                    for line in f:
                        try:
                            entry = json.loads(line)
                            cid = entry.get('case_id')
                            if cid:
                                uids.append(cid)
                        except: continue
            
            latest_uids = uids[-self.max_cache_size:]
            for cid in latest_uids:
                self.processed_uids[cid] = True
                
            self.logger.info(f"Đã nạp {len(self.processed_uids)} UID từ lịch sử logs.")
        except Exception as e:
            self.logger.error(f"Lỗi khi nạp processed_uids: {e}")

    def _get_content_hash(self, text):
        """Tạo hash từ nội dung văn bản đã chuẩn hóa."""
        normalized = normalize_text_for_hashing(text)
        if not normalized:
            return None
        return hashlib.md5(normalized.encode()).hexdigest()

    async def process(self, message_data):
        """
        Workflow chuẩn: 
        1. Check Structural Duplicate (Pre-LLM)
        2. LLM Analysis
        3. Check Contextual Duplicate (Post-LLM)
        4. Alerting & Logging
        """
        original_text = message_data.get('text', '')
        if not original_text:
            return None

        # --- STAGE 1: Structural Deduplication (Pre-LLM) ---
        content_hash = self._get_content_hash(original_text)
        if content_hash and content_hash in self.content_hashes:
            self.logger.info("Bỏ qua tin nhắn trùng lặp cấu trúc (Pre-LLM)")
            self._log_skipped("skipped_log.jsonl", "Duplicate Content Hash", message_data)
            return None
        
        # Thêm vào cache RAM tạm thời (sliding window)
        if content_hash:
            self.content_hashes[content_hash] = True
            if len(self.content_hashes) > 1000:
                self.content_hashes.popitem(last=False)

        # 1. Chuẩn bị văn bản
        orig, trans = await self._prepare_text(message_data)
        if not orig:
            return None

        # 2. Thực hiện phân tích LLM
        analysis = await self.run(trans)
        
        # 3. Xử lý lỗi phân tích
        if not analysis:
            return self._log_skipped("skipped_log.jsonl", "LLM Analysis Failed", message_data)

        # --- STAGE 2: Contextual Deduplication (Post-LLM) ---
        case_id = analysis.get('_case_id') or self._get_case_id(analysis)
        
        result = {
            "analysis": analysis, 
            "original_text": original_text, 
            "translated_text": trans,
            "case_id": case_id, 
            "module": self.module_name, 
            "timestamp": time.time(), 
            "metadata": message_data
        }

        if analysis.get("relevant") is False:
            reason = analysis.get("reason_skipped", "Không liên quan")
            self._log_skipped("skipped_log.jsonl", f"Irrelevant: {reason}", message_data, analysis)
            return result

        if self.is_duplicate(case_id):
            self.logger.info(f"Bỏ qua tin nhắn trùng lặp ngữ cảnh (Post-LLM): {case_id}")
            result["skip_reason"] = "Duplicate Context"
            self._log_skipped("skipped_log.jsonl", "Duplicate Context Hash", message_data, case_id=case_id)
            return result

        # 4. Cập nhật dữ liệu tri thức
        self._track_intelligence_data(analysis, case_id)

        # 5. Kiểm tra ngưỡng điểm và phát cảnh báo
        threshold = self.config.get('modules', {}).get(self.module_name, {}).get('severity_threshold', 6)
        score = analysis.get('severity_score', 0)
        
        if score >= threshold:
            self.update_cache(case_id, original_text)
            self.logger.info(f"Kết quả phân tích hợp lệ (Score: {score} >= {threshold})")
            asyncio.create_task(self._append_jsonl("notified_log.jsonl", result))
            result["is_alert"] = True
            return result
        else:
            reason = f"Score below threshold ({score} < {threshold})"
            result["skip_reason"] = reason
            self._log_skipped("skipped_log.jsonl", reason, message_data, analysis)
            return result

    async def _prepare_text(self, message_data):
        """
        Chuẩn bị văn bản cho LLM:
        - Trích xuất URL đầu tiên làm source_url.
        - Loại bỏ hashtags để giảm nhiễu.
        - Giữ nguyên các phần nội dung khác (URLs, Key points, v.v.) để LLM tự hiểu.
        - Dọn dẹp khoảng trắng dư thừa.
        """
        original_text = message_data.get('text', '')
        if not original_text:
            return None, None

        self.logger.info(f"Đang chuẩn bị văn bản (đơn giản hóa) cho module {self.module_name}...")
        
        # 0. Trích xuất link đầu tiên tìm thấy để gửi notification sau này
        urls = re.findall(r'https?://\S+', original_text)
        first_url = urls[0] if urls else ""

        # 1. Làm sạch văn bản
        cleaned_text = original_text
        
        # - Xóa Hashtags
        cleaned_text = re.sub(r'#\S+', '', cleaned_text)
        
        # - Dọn dẹp khoảng trắng
        cleaned_text = re.sub(r'\s{2,}', ' ', cleaned_text).strip()

        # Cập nhật metadata
        message_data['raw_text'] = original_text
        message_data['cleaned_text'] = cleaned_text
        message_data['source_url'] = first_url
        
        return original_text, cleaned_text

    def _get_case_id(self, analysis):
        """Tạo định danh duy nhất cho bản tin."""
        main_topic = analysis.get('main_topic', 'N/A')
        sub_topic = analysis.get('sub_topic', '')
        entities = analysis.get('affected_entities', [])
        return generate_case_id(main_topic, sub_topic, entities)

    def _track_intelligence_data(self, analysis, case_id):
        """Cập nhật các cơ sở dữ liệu về chủ đề, mã độc và nhóm tin tặc."""
        self._update_dynamic_topics(analysis.get('main_topic', 'N/A'), analysis.get('sub_topic', ''))
        
        malware_names = analysis.get("malware_names", [])
        threat_actors = analysis.get("threat_actors", [])
        
        # Log mã độc
        if malware_names:
            for name in malware_names:
                asyncio.create_task(self._append_jsonl("malware_db.jsonl", {
                    "timestamp": time.time(),
                    "type": "malware",
                    "name": name,
                    "case_id": case_id
                }))
        
        # Log nhóm tin tặc
        if threat_actors:
            for actor in threat_actors:
                asyncio.create_task(self._append_jsonl("malware_db.jsonl", {
                    "timestamp": time.time(),
                    "type": "threat_actor",
                    "name": actor,
                    "case_id": case_id
                }))

    def _finalize_processing(self, analysis, original_text, translated_text, case_id, message_data):
        """Kiểm tra ngưỡng điểm và ghi log kết quả cuối cùng."""
        threshold = self.config.get('modules', {}).get(self.module_name, {}).get('severity_threshold', 6)
        score = analysis.get('severity_score', 0)
        
        result = {
            "analysis": analysis, 
            "original_text": original_text, 
            "translated_text": translated_text,
            "case_id": case_id, 
            "module": self.module_name, 
            "timestamp": time.time(), 
            "metadata": message_data
        }

        if score >= threshold:
            self.update_cache(case_id, original_text)
            self.logger.info(f"Kết quả phân tích hợp lệ (Score: {score} >= {threshold})")
            asyncio.create_task(self._append_jsonl("notified_log.jsonl", result))
            return result
        else:
            self.logger.info(f"Bỏ qua cảnh báo do điểm thấp ({score} < {threshold})")
            return self._log_skipped("skipped_log.jsonl", f"Score below threshold ({score} < {threshold})", message_data, analysis)

    def _log_skipped(self, filename, reason, message_data, analysis=None, case_id=None):
        """Helper để ghi log các bản tin bị bỏ qua."""
        entry = {"timestamp": time.time(), "reason": reason, "message": message_data}
        if analysis: entry["analysis"] = analysis
        if case_id: entry["case_id"] = case_id
        asyncio.create_task(self._append_jsonl(filename, entry))
        return None

    async def _append_jsonl(self, filename, entry):
        """Helper to append a JSON entry to a .jsonl file asynchronously."""
        actual_filename = f"{self.module_name}_{filename}"
        filepath = os.path.join("logs", actual_filename)
        try:
            async with aiofiles.open(filepath, mode='a', encoding='utf-8') as f:
                await f.write(json.dumps(entry, ensure_ascii=False) + '\n')
        except Exception as e:
            self.logger.error(f"Lỗi khi ghi log vào {filepath}: {e}")

    async def run_analysis(self, text, system_prompt=None, schema_desc=None, expected_schema=None):
        llm_config = self.config.get("groq_server")
        
        # Validation: Ensure Groq is configured and not using placeholder
        if not llm_config:
            self.logger.error("Groq configuration is missing. Analysis stopped.")
            return None
            
        api_key = llm_config.get("api_key", "")
        if not api_key or api_key == "${GROQ_API_KEY}":
            self.logger.error("Chưa cấu hình GROQ_API_KEY trong file .env. Phân tích bị dừng.")
            return None
            
        all_topics = self.config.get("monitored_topics", {})
        module_topics = all_topics.get(self.module_name, {})
        return await analyze_message(text, llm_config, module_topics, system_prompt, schema_desc, expected_schema)

    def is_duplicate(self, case_id):
        # Kiểm tra trực tiếp trong RAM (O(1))
        if case_id in self.processed_uids:
            # Move to end (most recent)
            self.processed_uids.move_to_end(case_id)
            return True
        return False

    def update_cache(self, case_id, text):
        # Lưu vào RAM (Persistence đã được xử lý bởi file log notified_log.jsonl)
        if case_id in self.processed_uids:
            self.processed_uids.move_to_end(case_id)
        else:
            self.processed_uids[case_id] = True # value can be anything
            if len(self.processed_uids) > self.max_cache_size:
                self.processed_uids.popitem(last=False) # pop oldest


    def _update_dynamic_topics(self, main_topic, sub_topic):
        """Cập nhật tri thức về chủ đề. Chỉ thêm sub-topic vào Main Topic sẵn có."""
        try:
            if not main_topic or main_topic == "N/A":
                return

            updated = False
            current_config = load_config()
            monitored = current_config.get('monitored_topics', {}).get(self.module_name, {})
            
            # Tìm Main Topic khớp (không phân biệt hoa thường)
            actual_main = next((m for m in monitored.keys() if m.lower() == main_topic.lower()), None)
            
            if actual_main:
                # Chỉ thêm nếu sub_topic chưa tồn tại
                if sub_topic and sub_topic.lower() not in [s.lower() for s in monitored[actual_main]]:
                    monitored[actual_main].append(sub_topic.title())
                    updated = True
                    self.logger.info(f"Đã thêm sub-topic mới: {sub_topic} vào {actual_main}")
            else:
                # Nếu không khớp Main Topic nào, ta không tự ý thêm Main Topic mới để tránh ảo giác
                self.logger.debug(f"Bỏ qua cập nhật Topic mới (Drift protection): {main_topic}")

            if updated:
                current_config['monitored_topics'][self.module_name] = monitored
                save_config(current_config)
                self.config = current_config
        except Exception as e:
            self.logger.error(f"Lỗi khi cập nhật dynamic topics: {e}")

    async def run(self, text):
        raise NotImplementedError("Subclasses must implement run method")
