import asyncio
import json
import itertools
from telethon import TelegramClient, events
from core.config_loader import load_config, save_config
from core.state_manager import StateManager
from utils.logger import get_logger

logger = get_logger(__name__)

# Global state
_work_queue = None
_client = None
_state_manager = StateManager("state.json")
_queue_counter = itertools.count()

def get_monitored_chat_ids():
    """Lấy danh sách channel IDs từ config mới nhất"""
    config = load_config()
    channels = config.get('channels', {})
    ids = []
    for cid in channels.keys():
        try:
            ids.append(int(cid))
        except:
            pass
    return ids

async def sync_unread_messages(client, work_queue):
    """Đồng bộ tin nhắn chưa đọc từ các kênh đã cấu hình"""
    logger.info("Bắt đầu đồng bộ tin nhắn chưa đọc...")
    config = load_config()
    channels = config.get('channels', {})
    
    # Lấy state hiện tại
    state = await _state_manager.get_all()
    channel_states = state.get('channels', {})
    updated = False

    # Lấy danh sách hội thoại để biết unread_count
    dialogs = await client.get_dialogs()
    unread_map = {d.id: d.unread_count for d in dialogs}

    for channel_id_str, info in channels.items():
        try:
            channel_id = int(channel_id_str)
            # Lấy last_id từ state_manager, nếu không có lấy từ config
            last_id = channel_states.get(channel_id_str, {}).get('last_id', info.get('last_id', 0))
            unread_count = unread_map.get(channel_id, 0)
            
            logger.info(f"Kiểm tra kênh {info.get('name')} ({channel_id}): last_id={last_id}, unread_count={unread_count}")
            
            if last_id == -1:
                # Cơ chế tự động nhảy tới tin mới nhất để tránh bùng nổ request
                async for msg in client.iter_messages(channel_id, limit=1):
                    await _state_manager.update_channel_state(channel_id_str, {"last_id": msg.id})
                    # Đồng bộ ngược lại config.json
                    config['channels'][channel_id_str]['last_id'] = msg.id
                    updated = True
                    logger.info(f"Kênh {channel_id} có last_id = -1. Đã tự động nhảy tới tin mới nhất: {msg.id}")
                continue

            if last_id == 0:
                if unread_count > 0:
                    # Nếu có tin chưa đọc, lấy tối đa 50 tin gần nhất
                    limit = min(unread_count, 50)
                    logger.info(f"Phát hiện {unread_count} tin chưa đọc. Đang lấy {limit} tin để phân tích...")
                    
                    messages = []
                    async for msg in client.iter_messages(channel_id, limit=limit):
                        messages.append(msg)
                    
                    # Xử lý từ tin cũ nhất đến tin mới nhất (trong tập hợp unread)
                    for msg in reversed(messages):
                        message_data = {
                            "id": msg.id,
                            "chat_id": channel_id,
                            "timestamp": msg.date.timestamp(),
                            "text": msg.raw_text,
                            "source": str(channel_id)
                        }
                        # LUÔN SỬ DỤNG 3-TUPLE CHO PRIORITY QUEUE
                        await work_queue.put((10, next(_queue_counter), message_data))
                        
                        # Cập nhật state qua manager
                        await _state_manager.update_channel_state(channel_id_str, {"last_id": msg.id})
                        config['channels'][channel_id_str]['last_id'] = msg.id
                        updated = True
                    logger.info(f"Đã hoàn thành sync {len(messages)} tin chưa đọc cho kênh {channel_id}")
                else:
                    # Nếu không có tin chưa đọc, chỉ lấy 1 tin cuối để đặt mốc ID
                    async for msg in client.iter_messages(channel_id, limit=1):
                        await _state_manager.update_channel_state(channel_id_str, {"last_id": msg.id})
                        config['channels'][channel_id_str]['last_id'] = msg.id
                        updated = True
                        logger.info(f"Kênh {channel_id} không có tin chưa đọc. Đã đặt mốc last_id = {msg.id}")
            else:
                # Nếu đã có last_id (những lần chạy sau), lấy tối đa 50 tin mới nhất lớn hơn ID đó
                messages = []
                async for msg in client.iter_messages(channel_id, min_id=last_id, limit=50):
                    messages.append(msg)
                
                for msg in reversed(messages):
                    message_data = {
                        "id": msg.id,
                        "chat_id": channel_id,
                        "timestamp": msg.date.timestamp(),
                        "text": msg.raw_text,
                        "source": str(channel_id)
                    }
                    # LUÔN SỬ DỤNG 3-TUPLE CHO PRIORITY QUEUE
                    await work_queue.put((10, next(_queue_counter), message_data))
                    await _state_manager.update_channel_state(channel_id_str, {"last_id": msg.id})
                    config['channels'][channel_id_str]['last_id'] = msg.id
                    updated = True
                    logger.info(f"Đã sync tin nhắn {msg.id} từ kênh {channel_id} (min_id logic giới hạn 50 tin)")
        
        except Exception as e:
            logger.error(f"Lỗi khi sync kênh {channel_id_str}: {e}")

    if updated:
        save_config(config)
        logger.info("Đã cập nhật mốc last_id vào state manager và config.json.")

async def start(work_queue):
    global _work_queue, _client
    _work_queue = work_queue
    
    config = load_config()
    api_id = config['telegram']['api_id']
    api_hash = config['telegram']['api_hash']
    
    monitored_ids = get_monitored_chat_ids()
    logger.info(f"Listener đang khởi động. Danh sách giám sát: {monitored_ids}")
    
    _client = TelegramClient('user_session', api_id, api_hash)
    
    # Đăng ký handler động
    @_client.on(events.NewMessage)
    async def global_handler(event):
        # Luôn lấy danh sách mới nhất để không bỏ lỡ kênh mới thêm
        current_monitored = get_monitored_chat_ids()
        
        if event.chat_id in current_monitored:
            logger.info(f"Nhận tin nhắn mục tiêu từ: {event.chat_id}")
            
            message_data = {
                "id": event.id,
                "chat_id": event.chat_id,
                "timestamp": event.date.timestamp(),
                "text": event.raw_text,
                "source": str(event.chat_id)
            }
            
            if _work_queue:
                # LUÔN SỬ DỤNG 3-TUPLE CHO PRIORITY QUEUE
                await _work_queue.put((10, next(_queue_counter), message_data))
                logger.info(f"Đã đưa tin nhắn {event.id} vào work_queue (Priority: 10)")
            
            # Cập nhật last_id trong state qua manager
            await _state_manager.update_channel_state(str(event.chat_id), {"last_id": event.id})
        else:
            # Log mức debug để kiểm tra
            logger.debug(f"Bỏ qua tin nhắn từ chat_id: {event.chat_id}")

    retry_delay = 1
    max_delay = 60

    while True:
        try:
            logger.info(f"Đang kết nối Telegram (Retry delay: {retry_delay}s)...")
            await _client.start()
            logger.info("Đã kết nối Telegram. Đang đồng bộ danh sách hội thoại...")
            await _client.get_dialogs()
            
            # Thực hiện sync tin nhắn cũ trước khi bắt đầu listen real-time
            await sync_unread_messages(_client, _work_queue)
            
            logger.info("Đồng bộ hoàn tất. Listener đã sẵn sàng.")
            
            # Reset delay sau khi kết nối thành công
            retry_delay = 1
            
            await _client.run_until_disconnected()
        except asyncio.CancelledError:
            logger.info("Listener đã bị hủy.")
            break
        except Exception as e:
            logger.error(f"Lỗi trong Listener: {e}. Đang thử lại sau {retry_delay}s...")
            await asyncio.sleep(retry_delay)
            # Exponential backoff
            retry_delay = min(retry_delay * 2, max_delay)
        finally:
            if _client and _client.is_connected():
                await _client.disconnect()

if __name__ == '__main__':
    # Hỗ trợ chạy độc lập nếu cần (nhưng nên chạy qua main.py)
    q = asyncio.PriorityQueue()
    asyncio.run(start(q))
