# simple_osint: OMNI-TRACE OSINT System (Async Architecture)

`simple_osint` là hệ thống giám sát OSINT đa nhiệm trên Telegram, sử dụng LLM để phân tích và cảnh báo rủi ro tài chính, an ninh dữ liệu. Hệ thống sử dụng kiến trúc hàng đợi không đồng bộ (Asyncio Queue) để tối ưu hiệu năng và đơn giản hóa vận hành.

## 🚀 Cấu trúc Hệ thống

Hệ thống được thiết kế theo mô hình **Producer-Consumer** sử dụng các hàng đợi bộ nhớ (`asyncio.Queue`):

- **`main.py`**: Điểm khởi đầu của ứng dụng, khởi tạo các hàng đợi và điều phối các thành phần.
- **`listenner.py`**: Producer - Lắng nghe tin nhắn mới và đồng bộ tin chưa đọc từ các channel Telegram. Đẩy dữ liệu vào `raw_queue`.
- **`worker.py`**: Consumer - Worker pool đa nhiệm. Tự động load logic từ các module (`modules/sni`, `modules/mti`) để phân tích LLM. Phân loại tin và đẩy vào `alert_queue` hoặc `audit_queue`.
- **`notification.py`**: Consumer - Quản lý đa Bot (Main Bot & Audit Bot) để gửi thông báo kết quả phân tích tới Telegram.
- **`core/`**: Chứa các logic cốt lõi (LLM Engine, Base Processor, Config Loader, State Manager).
- **`modules/`**: Chứa logic xử lý riêng biệt cho từng loại tin (Service Intelligence, Threat Intelligence).
- **`data/`**: Chứa các file tri thức (knowledge base) như `mti_master_list.json` đã được làm sạch và chuẩn hóa.

## 🛠 Công nghệ sử dụng

- **Python 3.12+** & **Asyncio**: Quản lý hàng đợi và tác vụ đồng thời cực nhanh.
- **Telethon**: Giao tiếp với Telegram API (User & Bot sessions).
- **LLM Engine**: Sử dụng `llama.cpp` server với model **Arcee-VyLinh** (tối ưu tiếng Việt).
- **uv**: Công cụ quản lý phụ thuộc và môi trường ảo (Virtualenv).

## 📖 Tài liệu hướng dẫn

Vui lòng tham khảo các file tài liệu chi tiết trong thư mục `docs/`:

- [**Contributing Guide**](docs/CONTRIBUTING.md): Hướng dẫn thiết lập môi trường phát triển, cài đặt và quy ước mã nguồn.
- [**Operations Runbook**](docs/RUNBOOK.md): Hướng dẫn vận hành, giám sát, xử lý sự cố và quy trình rollback.

## ⚙️ Hướng dẫn vận hành nhanh

1. **Cài đặt**: Chạy file `./install.sh` (Hỗ trợ tốt nhất trên Ubuntu/WSL).
2. **Cấu hình**: Copy `.env.example` thành `.env` và điền các API Token.
3. **Chạy hệ thống**:
   ```bash
   sudo systemctl start llama_server
   sudo systemctl start simple_osint
   ```
4. **Kiểm tra**: Chạy `./health_check.sh` để xem trạng thái hệ thống.

## 📜 Quy ước Phát triển

- **Bảo mật**: Tuyệt đối không hardcode bí mật. Sử dụng `.env` cho mọi cấu hình nhạy cảm.
- **Mở rộng**: Mọi module mới phải kế thừa `core.base_processor.BaseProcessor`.
- **Tri thức**: Cập nhật `data/mti_master_list.json` khi có malware hoặc actor mới (đảm bảo không trùng lặp và đúng định dạng).
- **Kiểm thử**: Luôn bổ sung test case trong thư mục `tests/` và đảm bảo `pytest` vượt qua trước khi push code.
