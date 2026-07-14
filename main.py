import asyncio
import listenner
import worker
import notification
import itertools
from core import retry_manager
from utils.logger import get_logger

logger = get_logger("Main")
# Counter dùng để làm tie-breaker cho PriorityQueue
_queue_counter = itertools.count()

async def retry_loop(work_queue):
    """Vòng lặp định kỳ tải tin nhắn lỗi từ cache và đưa lại vào hàng đợi với ĐỘ ƯU TIÊN CAO."""
    while True:
        try:
            # Đợi 5 phút giữa mỗi lần retry
            await asyncio.sleep(300)
            
            failed_messages = await retry_manager.load_and_clear_failed_messages()
            if failed_messages:
                logger.info(f"Đang đưa {len(failed_messages)} tin nhắn từ cache vào hàng đợi với ƯU TIÊN CAO (Priority 1)...")
                for msg in failed_messages:
                    # Priority 1: Cao hơn tin nhắn mới (Priority 10)
                    # Sử dụng _queue_counter làm tie-breaker tránh lỗi so sánh dict
                    await work_queue.put((1, next(_queue_counter), msg))
        except Exception as e:
            logger.error(f"Lỗi trong retry_loop: {e}")

async def main():
    logger.info("Khởi động hệ thống MB-SOC (Lõi Async + Priority Queue)...")
    
    # Khởi tạo các hàng đợi chia sẻ (Sử dụng PriorityQueue cho work_queue)
    work_queue = asyncio.PriorityQueue()
    alert_queue = asyncio.Queue()
    audit_queue = asyncio.Queue() # Hàng đợi cho Audit Bot
    
    # Chạy tất cả các thành phần đồng thời
    try:
        await asyncio.gather(
            listenner.start(work_queue),
            worker.start(work_queue, alert_queue, audit_queue),
            notification.start(alert_queue, audit_queue),
            retry_loop(work_queue)
        )
    except Exception as e:
        err_msg = f"Hệ thống gặp lỗi nghiêm trọng: {e}"
        logger.critical(err_msg, exc_info=True)
        await notification.send_critical_alert(err_msg)
    except KeyboardInterrupt:
        logger.info("Hệ thống đang dừng theo yêu cầu người dùng...")

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        err_msg = f"Hệ thống crash ở tầng chạy chính: {e}"
        logger.critical(err_msg, exc_info=True)
        try:
            asyncio.run(notification.send_critical_alert(err_msg))
        except Exception as alert_err:
            logger.error(f"Không thể gửi thông báo lỗi crash chính: {alert_err}")
