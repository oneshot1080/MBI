# Hướng dẫn Thiết lập & Vận hành Cục bộ (Local Setup & Operations Guide)

Tài liệu này cung cấp hướng dẫn chi tiết để thiết lập, kiểm thử và vận hành nền tảng **MTI** trên môi trường phát triển cục bộ. Toàn bộ cơ sở dữ liệu vận hành, nhật ký công việc và các artifact được lưu trữ độc lập tại thư mục `data/` trong thư mục gốc của dự án (`<repo-root>`).

Để có cái nhìn tổng quan về hệ thống, vui lòng tham khảo [README chính](README.md) và [Runbook vận hành](docs/operations-runbook.md).

---

## 1. Cài đặt & Chuẩn bị môi trường (Prerequisites & Installation)

Đảm bảo máy trạm đã cài đặt **Python 3.12+** và công cụ quản lý gói **`uv`**.

```powershell
# Chuyển đến thư mục gốc của repository
Set-Location <repo-root>

# Đồng bộ môi trường ảo và cài đặt đầy đủ các gói phụ thuộc cho phát triển
uv sync --group dev
```

### Cấu hình biến môi trường (`.env`)
Nếu chưa có file `.env`, hãy sao chép từ file mẫu `.env.example`:
```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```
Điền các giá trị xác thực cần thiết:
- API Key cho LLM Analyzer (`COMMANDCODE_API_KEY` hoặc `OPENAI_API_KEY`).
- Telegram API ID và API Hash của tài khoản thu thập/phát tin.
- **Lưu ý an toàn:** Tuyệt đối không commit file `.env` hoặc API keys vào hệ thống quản lý phiên bản (Git).

---

## Dữ liệu và session (Data & Session Management)

Dữ liệu vận hành cục bộ được duy trì liên tục qua các lần khởi động lại máy chủ. Khi cần thiết lập môi trường mới từ dữ liệu mẫu hoặc bản sao lưu có sẵn, bạn có thể thực hiện thao tác khởi tạo snapshot mà không cần kết nối tới máy chủ từ xa.

### Cấu trúc thư mục snapshot chuẩn:
```text
<snapshot-path>/
├── mti/
│   ├── mti-state.sqlite
│   └── telegram.session
├── sni/
│   ├── sni-state.sqlite
│   └── telegram.session
└── x-mti-news/
    ├── state.sqlite
    └── telegram.session
```

### Khởi tạo dữ liệu từ snapshot:
```powershell
.\Setup-Local.ps1 -Snapshot <snapshot-path>
```

- Sử dụng `-SessionFile` nếu muốn sao chép một file session Telegram dùng chung cho các profile.
- Luôn dừng các tiến trình đang chạy trước khi thực hiện khởi tạo lại với cờ `-Replace`.
- Hệ thống hỗ trợ cơ chế tự động bootstrap vị trí tin nhắn mới nhất nếu phát hiện checkpoint chưa được khởi tạo, bỏ qua khối lượng tin nhắn tồn đọng cũ.

---

## 3. Khởi chạy hệ thống (Running Locally)

### Khởi chạy Console quản trị kèm Realtime Worker:
```powershell
.\Start-MBI.ps1 -Profile mti -NoBrowser
```

Truy cập giao diện quản trị Web tại: `http://127.0.0.1:8501`.

### Các tham số tùy chỉnh:
- `-NoRealtime`: Khởi chạy Web Console ở chế độ chỉ đọc / thao tác thủ công, tắt các worker lắng nghe nền.
- `-NoBrowser`: Không tự động mở tab trình duyệt sau khi máy chủ khởi động thành công.
- `MBI_PORT`: Tùy chỉnh cổng mạng lắng nghe (mặc định `8501`).

Để dừng dịch vụ, nhấn `Ctrl+C` tại cửa sổ dòng lệnh terminal. Việc đóng trình duyệt web sẽ không làm dừng tiến trình xử lý nền của Python.

---

## Cập nhật source thủ công (Manual Source Updates & Git Sync)

Mã nguồn được đồng bộ và cập nhật thông qua quy trình Git tiêu chuẩn (`git fetch`, `git merge`, hoặc `git cherry-pick`), đảm bảo tính minh bạch và lịch sử theo dõi rõ ràng.

Khi đồng bộ mã nguồn:
1. Kiểm tra trạng thái thư mục làm việc để đảm bảo không có xung đột chưa giải quyết (`git status`).
2. Các file cấu hình cá nhân (`.env`), dữ liệu vận hành cục bộ (`data/`) đã được cấu hình trong `.gitignore` và luôn được giữ an toàn trong suốt quá trình pull/merge.
3. Khi cập nhật các file schema cấu hình (`config/profiles/`), hãy kiểm tra tính tương thích của các trường cấu hình TOML trước khi khởi động lại dịch vụ.

---

## 5. Mối quan hệ giữa các môi trường (Topology & Environment Isolation)

Mỗi cài đặt MTI hoạt động như một hệ thống khép kín và tự chủ:
- Không sử dụng cơ chế nhân bản trạng thái tự động hai chiều với các máy chủ khác.
- Vị trí checkpoint đọc tin và biên nhận gửi tin (delivery receipts) mang tính cục bộ tuyệt đối.
- Thuật ngữ "Local" mô tả kiến trúc triển khai độc lập, tự lưu trữ dữ liệu; hệ thống vẫn tương tác trực tiếp với mạng bên ngoài để tiếp nhận tin Telegram và gọi API của các mô hình LLM.
