# Bản đồ tài liệu kỹ thuật MTI (Documentation Index)

Tài liệu này cung cấp danh mục tra cứu toàn diện về kiến trúc, cơ chế vận hành và chuẩn mực thiết kế của nền tảng **MTI (MB Threat Intelligence)** tại thư mục gốc `<repo-root>`. Hệ thống hỗ trợ chạy trực tiếp trên máy trạm Windows cũng như triển khai đóng gói container qua Docker / Docker Compose.

---

## Bộ tài liệu chuẩn (Standard Documentation Catalog)

| Tài liệu | Nội dung & Phạm vi trọng tâm |
| :--- | :--- |
| [README chính](../README.md) | Giới thiệu dự án, tính năng cốt lõi, quickstart và kiến trúc tổng quan. |
| [Thiết lập môi trường](../README_LOCAL.md) | Hướng dẫn cài đặt, quản lý dữ liệu SQLite, Telegram session và khởi chạy cục bộ. |
| [Kiến trúc hệ thống](architecture.md) | Kiến trúc Hexagonal (Ports & Adapters), composition root, luồng xử lý và API/UI. |
| [Nguyên tắc thiết kế](design-principles.md) | Áp dụng nguyên lý SOLID, ranh giới transaction an toàn và các Design Pattern. |
| [Điều khiển & Kích hoạt](control-and-activation.md) | Vòng đời của SessionRealtimeManager, quản lý cấu hình và ma trận side effects. |
| [Runbook vận hành](operations-runbook.md) | Kiểm tra sức khỏe hệ thống hằng ngày, bảo trì cơ sở dữ liệu SQLite, backup và khắc phục sự cố. |
| [Hướng dẫn mở rộng cho lập trình viên](software-design-learning.md) | Lộ trình đọc code cho thành viên mới, công thức mở rộng rule, provider và ma trận test. |
| [Đặc tả Incident Registry](incident-registry-spec.md) | Định danh thực thể an ninh, thuật toán chống trùng lặp, schema SQLite và thao tác merge/split. |
| [Đặc tả REST API](api.md) | Danh mục chi tiết các API giám sát, Telemetry, Admin Ops, Incident Curation và Reports. |

---

## Lộ trình theo vai trò (Role-based Navigation Paths)

- **Kỹ sư vận hành (SRE / Operators):** Bắt đầu với [README](../README.md), [Điều khiển & Kích hoạt](control-and-activation.md), và [Runbook vận hành](operations-runbook.md).
- **Lập trình viên mới (New Developers):** Đọc [Hướng dẫn mở rộng](software-design-learning.md), sau đó lần theo luồng thực thi: `start.py` -> `mbi/local_runtime.py` -> `mbi_api/app.py` -> `mbi/runtime/session_realtime.py`.
- **Reviewers & Quản trị viên:** Xem lại các bất biến hệ thống, hợp đồng schema SQLite, bộ test suite và phân tích phạm vi ảnh hưởng (impact analysis) qua GitNexus.

---

## Nguồn chân lý theo loại thông tin (Source of Truth by Information Domain)

| Miền thông tin | Nguồn chân lý có thẩm quyền |
| :--- | :--- |
| Tham số khởi động, bind cổng mạng | `start.py`, `Start-MBI.ps1`, `docker-compose.yml` |
| Vòng đời tiến trình realtime | `SessionRealtimeManager` (`mbi/runtime/session_realtime.py`) |
| Bật/tắt profile, chọn analyzer, mode | `profile.toml`, `components.toml`, `service.toml` trong từng thư mục profile |
| Đường dẫn lưu trữ DB, reports, locks | `runtime.toml` trong từng thư mục profile |
| Quy tắc phát hiện, TTL khử trùng lặp | `rules.toml` và policy snapshot trong SQLite |
| Bí mật kết nối & API tokens | `providers.toml` và file cục bộ `.env` |
| Lịch sử tác vụ quản trị | Cơ sở dữ liệu SQLite tại `data/admin/jobs.sqlite` |
| Quản lý & gộp/tách sự cố | `scripts/agent_ops.py` (Agent Ops & Incident Registry) |
| Checkpoint, incident registry, outbox | File SQLite của từng profile (ví dụ `data/mti/state.sqlite`) |
| Kết quả gửi tin thành công | Biên nhận (receipts) trong outbox, không phụ thuộc vào checkpoint |
| Hợp đồng phân tích của LLM | JSON schemas (`schemas/`), prompt templates (`prompts/`) |

---

## Nguyên tắc bảo trì tài liệu (Documentation Maintenance Rules)

1. Viết tài liệu rõ ràng, chuyên nghiệp, giữ nguyên các thuật ngữ kỹ thuật và ký hiệu mã nguồn chuẩn xác.
2. Tuyệt đối không ghi các thông tin nhạy cảm (secrets, Telegram credentials, production tokens) vào tài liệu.
3. Khi hợp đồng mã nguồn hoặc API công khai thay đổi, luôn cập nhật tài liệu tương ứng và kiểm chứng lại qua test suite: `pytest tests/docs/`.
