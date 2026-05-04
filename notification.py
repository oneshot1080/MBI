import asyncio
import json
from telethon import TelegramClient
from core.config_loader import load_config
from utils.logger import get_logger

logger = get_logger(__name__)
config = load_config()

async def send_to_telegram(client, target_user_id, alert_data, is_audit=False):
    """Helper để gửi tin nhắn qua một bot client cụ thể"""
    try:
        metadata = alert_data.get('metadata', {})
        
        if is_audit:
            # Audit Bot: Gộp nội dung và các trường phân tích quan trọng vào 1 tin
            cleaned_content = metadata.get('cleaned_text', '')
            source_url = metadata.get('source_url', '')
            analysis = alert_data.get('analysis', {})
            
            if not cleaned_content:
                cleaned_content = alert_data.get('translated_text', "Nội dung trống")
            
            if len(cleaned_content) > 3000:
                cleaned_content = cleaned_content[:3000] + "..."
                
            # Xây dựng nội dung tin nhắn gộp
            msg_parts = [
                f"🔍 <b>[AUDIT LOG]</b>",
                f"📝 {cleaned_content}"
            ]
            
            if source_url:
                msg_parts.append(f"🔗 <b>Link gốc:</b> {source_url}")
            
            # Thêm thông tin phân tích LLM rút gọn
            msg_parts.append("\n📊 <b>LLM Analysis:</b>")
            msg_parts.append(f"• <b>Lý do bỏ qua:</b> {alert_data.get('skip_reason', 'N/A')}")
            msg_parts.append(f"• <b>Độ nghiêm trọng:</b> {analysis.get('severity_score', 'N/A')}/10")
            msg_parts.append(f"• <b>Main Topic:</b> {analysis.get('main_topic', 'N/A')}")
            msg_parts.append(f"• <b>Sub Topic:</b> {analysis.get('sub_topic', 'N/A')}")
            
            full_msg = "\n\n".join(msg_parts)
            await client.send_message(target_user_id, full_msg, parse_mode='html', link_preview=False)
        else:
            # Main Bot: Gửi toàn bộ nội dung tin nhắn gốc (như forward) và KHÔNG kèm phân tích
            original_content = alert_data.get('original_text', '')
            if not original_content:
                original_content = "Nội dung trống"
                
            if len(original_content) > 4096:
                original_content = original_content[:4090] + "..."
                
            await client.send_message(
                target_user_id, 
                f"📩 <b>Tin nhắn quan trọng:</b>\n\n{original_content}",
                parse_mode='html'
            )
            
    except Exception as e:
        logger.error(f"Lỗi khi gửi tin nhắn qua Bot (Audit={is_audit}): {e}")

async def bot_worker(queue, token, session_name, is_audit=False):
    """Worker dùng chung cho cả Main Bot và Audit Bot"""
    if not token or token == "YOUR_AUDIT_BOT_TOKEN_HERE":
        logger.warning(f"Bỏ qua khởi động {session_name} do chưa có Token.")
        return

    client = TelegramClient(session_name, config['telegram']['api_id'], config['telegram']['api_hash'])
    try:
        await client.start(bot_token=token)
        logger.info(f"Bot {session_name} đã kết nối.")
        
        target_user_id = int(config['telegram']['my_user_id'])
        
        # Đảm bảo bot biết thực thể người dùng trước khi gửi
        try:
            await client.get_entity(target_user_id)
            logger.info(f"Đã xác thực thực thể người dùng cho {session_name}")
        except Exception as e:
            logger.warning(f"Không thể lấy thực thể người dùng cho {session_name} ngay lập tức: {e}")

        while True:
            alert_data = await queue.get()
            await send_to_telegram(client, target_user_id, alert_data, is_audit=is_audit)
            queue.task_done()
    except Exception as e:
        logger.error(f"Lỗi trong {session_name} worker: {e}", exc_info=True)
    finally:
        await client.disconnect()

async def start(alert_queue, audit_queue=None):
    """Khởi chạy hệ thống thông báo đa bot"""
    logger.info("Đang khởi động Notification System...")
    
    tasks = [
        bot_worker(alert_queue, config['telegram']['bot_token'], 'bot_session', is_audit=False)
    ]
    
    if audit_queue:
        audit_token = config['telegram'].get('audit_bot_token', "YOUR_AUDIT_BOT_TOKEN_HERE")
        tasks.append(bot_worker(audit_queue, audit_token, 'audit_bot_session', is_audit=True))
    
    await asyncio.gather(*tasks)
