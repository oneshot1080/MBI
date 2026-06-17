import json
import os
import aiofiles
import time
from utils.logger import get_logger

logger = get_logger(__name__)

CACHE_FILE = "data/retry_cache.jsonl"
DEAD_LETTER_FILE = "data/dead_letter.jsonl"
MAX_RETRIES = 5

async def save_failed_message(message_data, module_name):
    """Lưu tin nhắn xử lý thất bại vào cache hoặc dead letter."""
    try:
        os.makedirs("data", exist_ok=True)
        
        # Tăng số lần thử lại
        retry_count = message_data.get("retry_count", 0) + 1
        message_data["retry_count"] = retry_count
        
        entry = {
            "timestamp": time.time(),
            "module": module_name,
            "data": message_data
        }
        
        # Chọn file đích: Nếu vượt quá MAX_RETRIES thì đưa vào dead letter
        target_file = DEAD_LETTER_FILE if retry_count > MAX_RETRIES else CACHE_FILE
        
        async with aiofiles.open(target_file, mode='a', encoding='utf-8') as f:
            await f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        
        if retry_count > MAX_RETRIES:
            logger.error(f"Tin nhắn {message_data.get('id')} đã vào DEAD LETTER (Lần thử: {retry_count})")
        else:
            logger.info(f"Đã cache tin nhắn {message_data.get('id')} (Lần thử: {retry_count})")
        return True
    except Exception as e:
        logger.error(f"Lỗi khi lưu retry cache: {e}")
        return False

async def load_and_clear_failed_messages():
    """Tải toàn bộ tin nhắn từ cả cache và dead letter, sau đó dọn dẹp."""
    messages = []
    
    # Danh sách các file cần quét (ưu tiên cache trước, dead letter sau)
    files_to_scan = [CACHE_FILE, DEAD_LETTER_FILE]
    
    for filepath in files_to_scan:
        if not os.path.exists(filepath):
            continue
            
        try:
            temp_messages = []
            async with aiofiles.open(filepath, mode='r', encoding='utf-8') as f:
                async for line in f:
                    if line.strip():
                        try:
                            entry = json.loads(line)
                            msg_data = entry["data"]
                            msg_data["is_retry"] = True
                            temp_messages.append(msg_data)
                        except json.JSONDecodeError:
                            continue
            
            # Xóa nội dung file sau khi đã đọc thành công
            async with aiofiles.open(filepath, mode='w', encoding='utf-8') as f:
                await f.write("")
            
            messages.extend(temp_messages)
        except Exception as e:
            logger.error(f"Lỗi khi tải file {filepath}: {e}")
            
    if messages:
        logger.info(f"Đã khôi phục tổng cộng {len(messages)} tin nhắn từ hệ thống lưu trữ thất bại.")
        
    return messages
