import asyncio
import json
import importlib
from core.config_loader import load_config
from utils.logger import get_logger

logger = get_logger("WorkerPool")
config = load_config()

# Map module names to their processor classes
PROCESSOR_CACHE = {}

def get_module_for_chat(chat_id, config):
    """Resolve module name from chat_id using config."""
    if not chat_id:
        return None
        
    chat_id_str = str(chat_id)
    channels = config.get('channels', {})
    
    # Try direct lookup
    if chat_id_str in channels:
        return channels[chat_id_str].get('module')
        
    return None

def get_processor(module_name):
    """Dynamically load and cache the processor instance for a module."""
    if module_name in PROCESSOR_CACHE:
        return PROCESSOR_CACHE[module_name]
    
    try:
        module_path = f"modules.{module_name.lower()}.processor"
        # Chuyển đổi 'sni' thành 'SNIProcessor'
        cls_name = f"{module_name.upper()}Processor"
        
        mod = importlib.import_module(module_path)
        cls = getattr(mod, cls_name)
        
        processor = cls()
        PROCESSOR_CACHE[module_name] = processor
        logger.info(f"Đã tải processor cho module: {module_name}")
        return processor
    except Exception as e:
        logger.error(f"Không thể tải processor cho {module_name}: {e}")
        return None

async def process_task(message_data, alert_queue, audit_queue):
    """Xử lý một tác vụ từ work_queue."""
    try:
        module_name = message_data.get('module')
        
        # Nếu thiếu module metadata, thử resolve từ chat_id trong config
        if not module_name:
            chat_id = message_data.get('chat_id')
            module_name = get_module_for_chat(chat_id, config)
            
        if not module_name:
            logger.warning(f"Không thể xác định module cho tin nhắn từ chat_id: {message_data.get('chat_id')}. Bỏ qua.")
            return

        processor = get_processor(module_name)
        if processor:
            result = await processor.process(message_data)
            if result:
                # Phân luồng tin nhắn
                if result.get("is_alert"):
                    await alert_queue.put(result)
                    logger.info(f"Đã gửi tin quan trọng tới alert_queue")
                else:
                    if audit_queue:
                        # Chỉ gửi vào audit_queue nếu lý do KHÔNG phải là Duplicate
                        if result.get("skip_reason") != "Duplicate":
                            await audit_queue.put(result)
                            logger.info(f"Đã gửi tin audit tới audit_queue")
                        else:
                            logger.info(f"Bỏ qua tin Duplicate trong Audit Log (Case ID: {result.get('case_id')})")
        else:
            logger.error(f"Không có processor cho module: {module_name}")
            
    except Exception as e:
        logger.error(f"Lỗi khi xử lý tác vụ: {e}", exc_info=True)

async def start(work_queue, alert_queue, audit_queue=None):
    logger.info("Worker Pool: Đã khởi động...")
    
    while True:
        try:
            priority, ts, message_data = await work_queue.get()
            await process_task(message_data, alert_queue, audit_queue)
            work_queue.task_done()
        except Exception as e:
            logger.error(f"Lỗi trong Worker Pool: {e}")
            await asyncio.sleep(1)
