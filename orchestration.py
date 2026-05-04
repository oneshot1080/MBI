import asyncio
import json
from core.config_loader import load_config
from utils.logger import get_logger

logger = get_logger(__name__)

def get_module_for_chat(chat_id, config):
    """Lấy module tương ứng với chat_id từ config"""
    channels = config.get('channels', {})
    # Chuyển chat_id sang string vì JSON keys luôn là string
    chat_info = channels.get(str(chat_id))
    if chat_info:
        return chat_info.get('module')
    return None

async def start(raw_queue, work_queue):
    """Điều hướng tin nhắn thô tới work_queue kèm metadata module"""
    logger.info("Orchestrator: Đã khởi động...")
    
    # Nạp config lúc bắt đầu task
    config = load_config()
    
    while True:
        try:
            message = await raw_queue.get()
            
            chat_id = message.get('chat_id')
            module = get_module_for_chat(chat_id, config)
            
            if module:
                message['module'] = module
                await work_queue.put(message)
                logger.info(f"Đã điều hướng tin nhắn {message.get('id')} tới work_queue (module: {module})")
            else:
                # Nếu không thấy, thử reload config một lần nữa (phòng trường hợp user vừa sửa)
                config = load_config()
                module = get_module_for_chat(chat_id, config)
                if module:
                    message['module'] = module
                    await work_queue.put(message)
                    logger.info(f"Đã điều hướng tin nhắn {message.get('id')} sau khi reload config.")
                else:
                    logger.warning(f"Không tìm thấy module cho chat_id: {chat_id}. Bỏ qua.")
            
            raw_queue.task_done()
                    
        except Exception as e:
            logger.error(f"Lỗi trong Orchestrator: {e}")
            await asyncio.sleep(1)
