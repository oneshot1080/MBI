import aiohttp
import asyncio
import json
import re
from utils.logger import get_logger

logger = get_logger(__name__)

class RateLimiter:
    def __init__(self, requests_per_second: int):
        self.delay = 1.0 / requests_per_second
        self.lock = asyncio.Lock()
        self.last_call = 0.0

    async def wait(self):
        async with self.lock:
            now = asyncio.get_event_loop().time()
            elapsed = now - self.last_call
            if elapsed < self.delay:
                await asyncio.sleep(self.delay - elapsed)
                self.last_call = asyncio.get_event_loop().time()
            else:
                self.last_call = now

# Global rate limiters for different providers
openrouter_limiter = RateLimiter(30)
cerebras_limiter = RateLimiter(30)
groq_limiter = RateLimiter(30)
default_limiter = RateLimiter(10)

class KeyManager:
    def __init__(self, name):
        self.name = name
        self.keys = []
        self.current_index = 0
        self.cooldowns = {} # key -> reset_time
        self.invalid_keys = set()

    def set_keys(self, keys_str: str):
        if not keys_str:
            self.keys = []
            return
        # Hỗ trợ cả danh sách ngăn cách bởi dấu phẩy và key đơn lẻ
        new_keys = [k.strip() for k in keys_str.split(",") if k.strip() and not k.startswith("${")]
        if new_keys != self.keys:
            self.keys = new_keys
            self.current_index = 0
            logger.info(f"KeyManager ({self.name}): Đã nạp {len(self.keys)} API keys.")

    def get_current_key(self):
        if not self.keys:
            return None
        
        now = asyncio.get_event_loop().time()
        # Duyệt tìm key không bị cooldown và không bị invalid
        for _ in range(len(self.keys)):
            key = self.keys[self.current_index]
            if key not in self.invalid_keys and (key not in self.cooldowns or now > self.cooldowns[key]):
                return key
            self.current_index = (self.current_index + 1) % len(self.keys)
        
        # Nếu tất cả đều cooldown/invalid, trả về None để chuyển provider hoặc log lỗi
        return None

    def mark_cooldown(self, key, seconds=60):
        if not key: return
        self.cooldowns[key] = asyncio.get_event_loop().time() + seconds
        # Chuyển ngay sang key tiếp theo
        self.current_index = (self.current_index + 1) % len(self.keys)
        logger.warning(f"KeyManager ({self.name}): Key {key[:10]}... bị tạm khóa trong {seconds}s. Đã chuyển sang key tiếp theo.")

    def mark_invalid(self, key):
        if not key: return
        self.invalid_keys.add(key)
        self.current_index = (self.current_index + 1) % len(self.keys)
        logger.error(f"KeyManager ({self.name}): Key {key[:10]}... KHÔNG HỢP LỆ (401). Đã loại bỏ key này khỏi danh sách xoay vòng.")

# Global instances
openrouter_key_manager = KeyManager("OpenRouter")
cerebras_key_manager = KeyManager("Cerebras")
groq_key_manager = KeyManager("Groq")

def _validate_result(result: dict, expected_schema: dict) -> bool:
    """Kiểm tra schema đơn giản sau khi parse."""
    if not expected_schema:
        return True
    
    # Kiểm tra severity_score nếu có
    if "severity_score" in result:
        try:
            val = result["severity_score"]
            if isinstance(val, str):
                if val.lower() in ('n/a', 'none', 'null', ''):
                    result["severity_score"] = 0
                else:
                    # Tìm số đầu tiên trong chuỗi (ví dụ: "7/10" -> 7)
                    num_match = re.search(r"\d+(\.\d+)?", val)
                    result["severity_score"] = float(num_match.group()) if num_match else 0
            
            score = float(result["severity_score"])
            # Tự sửa về khoảng chuẩn 0-10
            result["severity_score"] = max(0, min(10, score))
        except (ValueError, TypeError, AttributeError):
            logger.warning(f"[Validate] Không thể chuyển đổi severity_score: {result.get('severity_score')}")
            result["severity_score"] = 0

    return True


def _clean_and_extract_json(content: str) -> str | None:
    # Xóa markdown và rác
    content = re.sub(r"```(?:json)?", "", content)
    content = re.sub(r"```", "", content)
    content = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", "", content)
    # Xóa thẻ thinking của DeepSeek/LLaMA 3
    content = re.sub(r"(?i)<thinking>[\s\S]*?</thinking>", "", content)
    # Tìm JSON block
    match = re.search(r"\{[\s\S]*\}", content)
    if match:
        return match.group(0).strip()
    return None


async def analyze_message(text, config, monitored_topics=None, system_prompt=None, schema_desc=None, expected_schema=None):
    if not system_prompt:
        raise ValueError("system_prompt must be provided")

    # Define provider priority
    providers = [
        ("openrouter_server", openrouter_key_manager, openrouter_limiter),
        ("groq_server", groq_key_manager, groq_limiter),
        ("cerebras_server", cerebras_key_manager, cerebras_limiter),
        ("llama_server", None, default_limiter)
    ]

    logger.info(f"Phân tích tin nhắn: {text[:50]}...")
    
    formatted_system_prompt = system_prompt
    if "{SCHEMA_DESC}" in system_prompt and schema_desc:
        formatted_system_prompt = system_prompt.replace("{SCHEMA_DESC}", schema_desc)
    elif "{JSON_SCHEMA}" in system_prompt and schema_desc:
        formatted_system_prompt = system_prompt.replace("{JSON_SCHEMA}", schema_desc)

    # Tích hợp Few-shot Examples nếu có
    try:
        from core import few_shot_examples
        examples_text = "\n\nDƯỚI ĐÂY LÀ CÁC VÍ DỤ MẪU (FEW-SHOT):\n"
        
        # Quyết định chọn ví dụ dựa trên model hoặc schema (heuristic)
        if expected_schema and "main_topic" in str(expected_schema) and "is_attack_on_mb" in str(expected_schema):
            # SNI Brand Impact
            examples_text += f"VÍ DỤ 1 (Nhiễu - RELEVANT: FALSE):\nInput: {few_shot_examples.EXAMPLE_SNI_NEGATIVE_1['text']}\nOutput: {json.dumps(few_shot_examples.EXAMPLE_SNI_NEGATIVE_1['analysis'], ensure_ascii=False)}\n\n"
            examples_text += f"VÍ DỤ 2 (Quan trọng - RELEVANT: TRUE):\nInput: {few_shot_examples.EXAMPLE_SNI_POSITIVE_1['text']}\nOutput: {json.dumps(few_shot_examples.EXAMPLE_SNI_POSITIVE_1['analysis'], ensure_ascii=False)}"
        elif expected_schema and "cve_id" in str(expected_schema):
            # MTI Vulnerability
            examples_text += f"VÍ DỤ 1 (Quan trọng - RELEVANT: TRUE):\nInput: {few_shot_examples.EXAMPLE_MTI_POSITIVE_CVE['text']}\nOutput: {json.dumps(few_shot_examples.EXAMPLE_MTI_POSITIVE_CVE['analysis'], ensure_ascii=False)}"
        
        formatted_system_prompt += examples_text
    except Exception as e:
        logger.debug(f"Không thể tải few-shot examples: {e}")

    async with aiohttp.ClientSession() as session:
        for p_key, p_manager, p_limiter in providers:
            p_config = config.get(p_key)
            if not p_config:
                continue
            
            # Cập nhật keys nếu là provider có API key
            if p_manager:
                p_manager.set_keys(p_config.get("api_key", ""))
                if not p_manager.keys:
                    logger.debug(f"Bỏ qua {p_key}: Không tìm thấy API key.")
                    continue

            logger.info(f"Thử nghiệm với provider: {p_key}")
            
            payload = {
                "model": p_config.get("model", "arcee-vylinh"),
                "messages": [
                    {"role": "system", "content": formatted_system_prompt},
                    {"role": "user", "content": text},
                ],
                "temperature": 0.1,
                "max_tokens": 1024,
                "response_format": {"type": "json_object"},
            }

            max_retries = 3 if p_key != "llama_server" else 1
            for attempt in range(max_retries + 1):
                current_key = p_manager.get_current_key() if p_manager else None
                headers = {}
                if current_key:
                    headers["Authorization"] = f"Bearer {current_key}"
                
                await p_limiter.wait()

                try:
                    async with session.post(p_config["url"], json=payload, headers=headers, timeout=30) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            raw_content = data["choices"][0]["message"]["content"]
                            logger.info(f"[{p_key}] Kết quả phân tích (raw): {raw_content}")

                            cleaned = _clean_and_extract_json(raw_content)
                            if not cleaned: 
                                logger.warning(f"[{p_key}] Không thể trích xuất JSON. Thử lại...")
                                continue

                            try:
                                result = json.loads(cleaned)
                                
                                # ÉP KIỂU DỮ LIỆU CƠ BẢN
                                def force_bool(val):
                                    if isinstance(val, bool): return val
                                    if isinstance(val, (int, float)): return bool(val)
                                    if isinstance(val, str):
                                        v = val.lower().strip()
                                        if v in ('true', 'y', 'yes', '1'): return True
                                        if v in ('false', 'n', 'no', '0', 'none', 'null', 'n/a'): return False
                                    return None

                                if expected_schema:
                                    for field, expected_type in expected_schema.items():
                                        if field in result:
                                            val = result[field]
                                            try:
                                                if expected_type == bool:
                                                    result[field] = force_bool(val)
                                                elif expected_type in (int, float, (int, float)):
                                                    if isinstance(val, str):
                                                        num_match = re.search(r"[-+]?\d+(\.\d+)?", val)
                                                        result[field] = float(num_match.group()) if num_match else 0
                                                    elif isinstance(val, list):
                                                        result[field] = float(val[0])
                                                    else:
                                                        result[field] = float(val) if val is not None else 0
                                                elif expected_type == list and not isinstance(val, list):
                                                    result[field] = [str(val)] if val else []
                                            except: pass
                                        else:
                                            if expected_type == bool: result[field] = None
                                            elif expected_type in (int, float, (int, float)): result[field] = 0
                                            elif expected_type == list: result[field] = []
                                            else: result[field] = ""

                                score = result.get("severity_score", 0)
                                relevant = result.get("relevant")

                                if relevant is None and score >= 6:
                                    result["relevant"] = True
                                elif relevant is None:
                                    result["relevant"] = False

                                if result["relevant"] is False and not result.get("reason_skipped"):
                                    result["reason_skipped"] = "Model không cung cấp lý do bỏ qua."
                                
                                if result["relevant"] is True:
                                    result["reason_skipped"] = ""

                            except json.JSONDecodeError:
                                logger.warning(f"[{p_key}] JSONDecodeError. Thử lại...")
                                continue

                            if result.get("relevant") is False or _validate_result(result, expected_schema):
                                return result
                            
                            logger.warning(f"[{p_key}] Kết quả không hợp lệ schema. Thử lại...")
                            continue
                        
                        elif resp.status in (401, 403) and p_manager:
                            p_manager.mark_invalid(current_key)
                            if attempt < max_retries: continue
                            break # Fallback to next provider

                        elif resp.status == 429 and p_manager:
                            p_manager.mark_cooldown(current_key, seconds=300)
                            if attempt < max_retries: continue
                            break # Fallback to next provider

                        elif resp.status in (502, 503, 504) and attempt < max_retries:
                            backoff = min(2 ** attempt, 10)
                            logger.warning(f"[{p_key}] Transient error {resp.status}. Retry in {backoff}s")
                            await asyncio.sleep(backoff)
                            continue
                        else:
                            error_text = await resp.text()
                            logger.error(f"[{p_key}] Error: Status {resp.status}, Body: {error_text}")
                            break # Fallback to next provider

                except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                    if attempt < max_retries:
                        backoff = min(2 ** attempt, 10)
                        logger.warning(f"[{p_key}] Connection error: {e}. Retry in {backoff}s")
                        await asyncio.sleep(backoff)
                        continue
                    else:
                        logger.error(f"[{p_key}] Connection failed after {max_retries} retries: {e}")
                        break # Fallback to next provider
                except Exception as e:
                    logger.error(f"[{p_key}] Lỗi không xác định: {e}")
                    break # Fallback to next provider

    logger.error("Tất cả các providers đều thất bại.")
    return None
