import asyncio
import listenner
import orchestration
import worker
import notification
from utils.logger import get_logger

logger = get_logger("Main")

async def main():
    logger.info("Khởi động hệ thống MB-SOC (Lõi Async)...")
    
    # Khởi tạo các hàng đợi chia sẻ
    raw_queue = asyncio.Queue()
    work_queue = asyncio.Queue()
    alert_queue = asyncio.Queue()
    audit_queue = asyncio.Queue() # Hàng đợi cho Audit Bot
    
    # Chạy tất cả các thành phần đồng thời
    try:
        await asyncio.gather(
            listenner.start(raw_queue),
            orchestration.start(raw_queue, work_queue),
            worker.start(work_queue, alert_queue, audit_queue),
            notification.start(alert_queue, audit_queue)
        )
    except Exception as e:
        logger.critical(f"Hệ thống gặp lỗi nghiêm trọng: {e}", exc_info=True)
    except KeyboardInterrupt:
        logger.info("Hệ thống đang dừng theo yêu cầu người dùng...")

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
