# MTI Security Digest

MTI Security Digest là dịch vụ MTI-only, cấu hình tập trung, dùng để đọc một
kênh Telegram nguồn ở chế độ chỉ đọc, đánh giá nội dung theo rule bundle được
quản lý bằng Git qua Codex, rồi gửi Telegram summary kèm Markdown report.

README này là điểm vào cho quản trị viên mới: đọc nhanh để hiểu hệ thống đang
làm gì, lịch chạy ra sao, điều gì không được phá vỡ và cần mở tài liệu nào để
thao tác chi tiết.

## Mô hình vận hành trong 5 phút

```text
config/production.toml
  -> lấy các message ID mới sau checkpoint bền vững
  -> Codex trích xuất bằng chứng và tổng hợp theo rule bundle
  -> gửi Telegram summary + Markdown report
  -> chỉ commit checkpoint sau khi cả hai đầu ra được gửi thành công
```

[`config/production.toml`](config/production.toml) là nguồn chân lý production
duy nhất. Nó chọn chế độ chạy, ngày hoạt động, timezone, provider, rule bundle,
lịch chạy và interval. Thay đổi được quản lý qua Git và chỉ có hiệu lực ở batch
tiếp theo hoặc sau khi service được triển khai lại.

Nếu delivery thành công nhưng việc lưu checkpoint thất bại, batch sau có thể
gửi trùng report. Đây là chủ ý: hệ thống ưu tiên trùng lặp có thể kiểm tra hơn
là làm mất message.

## Chế độ chạy và lịch hoạt động

`triggered` dùng systemd timer đã được biên dịch. Mỗi lần chạy, service lấy mọi
message có ID lớn hơn checkpoint rồi kết thúc sau khi xử lý thành công.

Khi `realtime` được chọn, service được giới hạn theo ngày hoạt động và timezone
cấu hình, với lịch như sau:

| Thời điểm (Asia/Ho_Chi_Minh, ngày hoạt động) | Hành động realtime |
| --- | --- |
| 07:00 | Tổng hợp một batch lớn từ toàn bộ backlog sau checkpoint. |
| 08:00 | Tổng hợp phần 07:00–08:00, sau đó mới khởi động realtime listener. |
| 08:00–19:00 | Dispatch ngay hoặc theo microbatch, dùng `micro_batch_interval_minutes`. |
| 19:00 | Flush phần còn lại và dừng monitoring. |

Message xuất hiện ngoài giờ không bị checkpoint; chúng được thu hồi an toàn ở
lần catch-up kế tiếp. Giá trị đang áp dụng cho mode, ngày chạy, timezone và
microbatch nằm trong [`config/production.toml`](config/production.toml).

## Những nguyên tắc không được phá vỡ

1. Kênh Telegram nguồn luôn chỉ đọc; hệ thống không thay đổi unread flag.
2. Checkpoint chỉ được tiến sau khi Telegram summary **và** Markdown report đã
   được gửi thành công.
3. Config không hợp lệ hoặc systemd unit sinh ra không hợp lệ không được thay
   thế runtime đang hoạt động.

Chi tiết lý do và giới hạn khôi phục nằm trong [Operations Runbook](docs/RUNBOOK.md).

## Bản đồ kiến trúc

| Khu vực | Trách nhiệm |
| --- | --- |
| [`config/production.toml`](config/production.toml) | Mode, schedule, timezone, provider, rule và interval. |
| `mti_digest/configuration/` | Parse, validate và freeze configuration. |
| `mti_digest/composition/` | Chọn, đăng ký và wire concrete component theo config. |
| `mti_digest/application/` và `mti_digest/domain/` | Use case độc lập provider và business invariant. |
| `mti_digest/adapters/` | Tích hợp Telegram, Codex và filesystem. |
| `mti_digest/runtime/` và `mti_digest/deployment/` | Runtime triggered/realtime và sinh systemd deployment. |

Các layer `domain/` và `application/` không phụ thuộc adapter hay deployment.
Khi thêm hạ tầng/provider, thêm port implementation rồi đăng ký trong
composition thay vì làm use case cấp cao phụ thuộc trực tiếp vào hạ tầng. Xem
[System Overview](docs/architecture/system-overview.md) để biết dependency
rules và extension points.

## Tôi cần làm gì tiếp theo?

| Nhu cầu | Mở trước |
| --- | --- |
| Đổi rule, provider, mode, schedule hoặc microbatch interval | [`config/production.toml`](config/production.toml) |
| Deploy, kiểm tra health, xoay credential, recovery hoặc rollback | [Operations Runbook](docs/RUNBOOK.md) |
| Hiểu kiến trúc hoặc thêm adapter/provider | [System Overview](docs/architecture/system-overview.md) |
| Chỉnh code, bổ sung tính năng/config, test và chuẩn bị review | [Contributing Guide](docs/CONTRIBUTING.md) |

## Bản đồ tài liệu

- **README này:** định hướng hệ thống, lịch chạy, các bất biến và đường dẫn
  quyết định nhanh.
- **[System Overview](docs/architecture/system-overview.md):** kiến trúc
  config-based, ranh giới SOLID, dependency rules và cách mở rộng.
- **[Operations Runbook](docs/RUNBOOK.md):** bootstrap, deploy, diagnostics,
  recovery, rollback và quản lý secret trên production.
- **[`config/production.toml`](config/production.toml):** nguồn chân lý runtime
  cho cấu hình production.
- **[Contributing Guide](docs/CONTRIBUTING.md):** quy trình phát triển theo
  thứ tự, bản đồ “thêm gì ở đâu”, test và review.

## Local development

Python 3.12+ và `uv` là bắt buộc.

```bash
uv sync
uv run pytest
uv run python -m mti_digest validate --config config/production.toml
```

`validate` cũng kiểm tra Codex executable đã cấu hình và service account có thể
hoàn tất structured-output probe vô hại. Lệnh không đọc Telegram message.

Sau bootstrap, dùng dry run để kiểm tra mà không gửi report hoặc tiến
checkpoint:

```bash
uv run python -m mti_digest run --dry-run --config config/production.toml
```

Dry run vẫn có thể liên hệ Telegram và Codex; nó render report nhưng không gửi
report và không tiến checkpoint. Xem [Operations Runbook](docs/RUNBOOK.md) để
bootstrap production, quản lý credential, recovery và triển khai.
