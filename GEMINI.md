# simple_osint: OMNI-TRACE OSINT System (Async Architecture)

simple_osint là hệ thống giám sát OSINT đa nhiệm trên Telegram, sử dụng LLM để phân tích và cảnh báo rủi ro tài chính, an ninh dữ liệu. Hệ thống sử dụng kiến trúc hàng đợi không đồng bộ (Asyncio Queue) để tối ưu hiệu năng và đơn giản hóa vận hành.

## Cấu trúc Dự án

Hệ thống được thiết kế theo mô hình Producer-Consumer sử dụng các hàng đợi bộ nhớ:

- **`listenner.py`**: Lắng nghe tin nhắn mới và đồng bộ tin chưa đọc từ các channel Telegram. Đẩy dữ liệu vào `raw_queue`.
- **`orchestration.py`**: Định tuyến tin nhắn từ `raw_queue` sang `work_queue` dựa trên cấu hình module trong `config.json`.
- **`worker.py`**: Worker pool đa nhiệm. Tự động load logic từ các module (`modules/sni`, `modules/mti`) để phân tích LLM. Phân loại tin và đẩy vào `alert_queue` hoặc `audit_queue`.
- **`notification.py`**: Quản lý đa Bot (Main Bot & Audit Bot) để gửi thông báo tới Telegram.
- **`modules/`**: Chứa logic xử lý riêng biệt cho từng loại tin (Service Intelligence, Threat Intelligence).
- **`core/`**: Logic cốt lõi (LLM Engine, Base Processor, Config Loader).

## Công nghệ sử dụng

- **Python 3.12+**
- **Asyncio**: Quản lý hàng đợi và tác vụ đồng thời trong bộ nhớ.
- **Telethon**: Giao tiếp với Telegram API (User & Bot).
- **LLM (Ollama)**: Phân tích nội dung và trích xuất tri thức.

## Hướng dẫn vận hành

1. **Cài đặt**: Chạy file `install.sh` (trên Linux/WSL).
2. **Cấu hình**: Cập nhật thông tin API và Token trong file `.env`.
3. **Chạy hệ thống**:
   ```bash
   sudo systemctl start simple_osint
   ```

## Quy ước Phát triển

- **Bảo mật**: Không bao giờ hardcode Token hoặc API Key. Luôn sử dụng biến môi trường qua `.env`.
- **Module mới**: Kế thừa `core.base_processor.BaseProcessor` và triển khai phương thức `run`.
- **Tiếng Việt**: Sử dụng UTF-8 cho tất cả các file.
