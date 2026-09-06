# MBI Multi-Channel Intelligence Platform

> Bao gồm các domain profiles tích hợp sẵn: **MTI** (Cybersecurity & Threat Intelligence) và **SNI** (Service & Network Intelligence).

MBI là nền tảng thu thập và phân tích tin tức đa kênh thông minh từ các nguồn kênh Telegram ở chế độ chỉ đọc, phân tích theo bộ rule đã version hoá bằng Codex, tạo báo cáo chuẩn hoá có thể kiểm toán và gửi tới Telegram đích.

Repository này được tổ chức như một **modular monolith theo kiến trúc hexagonal**. Config quyết định thành phần và cách kích hoạt; application core chỉ điều phối các capability thông qua port, không biết Telegram, Codex, filesystem hay systemd được cài đặt như thế nào.

## Trạng thái production hiện tại

Nguồn chân lý là [`config/production.toml`](config/production.toml) và các file được include, không phải nội dung mô tả lịch sử.

| Thuộc tính | Giá trị hiện tại |
| --- | --- |
| Runtime mode | `triggered` |
| Múi giờ | `Asia/Ho_Chi_Minh` |
| Ngày hoạt động | Thứ Hai đến thứ Sáu |
| Khung giờ | 07:00–18:00, tính cả hai đầu |
| Chu kỳ | 60 phút |
| Unit được kích hoạt | `mti-digest.timer` |
| Service thực thi | `mti-digest.service`, kiểu `oneshot` |
| Source | Telegram user session, chỉ đọc |
| Analyzer | Codex CLI, model khai báo trong `config/providers.toml` |
| Publisher | Telegram Bot API |
| State | Filesystem tại `/var/lib/mti-digest` |

`realtime` vẫn là một capability được code hỗ trợ nhưng **không phải mode production đang hoạt động**. Các trường `[service.realtime]` vẫn được validate để có thể chuyển mode bằng config; chúng không tạo listener hoặc timer realtime khi `service.mode = "triggered"`.

## Mô hình tư duy trong hai phút

```text
production.toml + includes + environment secrets
                     │
                     ▼
            load + validate + freeze
                     │
                     ▼
       ComponentRegistry + ApplicationFactory
                     │
                     ▼
systemd timer ──► CLI run ──► Application ──► RunDigest
                                             │
             ┌───────────────┬───────────────┼───────────────┐
             ▼               ▼               ▼               ▼
          Source          Analyzer        Renderer        Publisher
             │               │               │               │
             └──────► manifest + report + delivery receipt ◄──┘
                                      │
                                      ▼
                         commit checkpoint cuối cùng
```

Một batch luôn đi theo thứ tự:

1. giữ `run.lock` để ngăn hai batch chạy đồng thời;
2. đọc checkpoint đã commit;
3. lấy các message có ID lớn hơn checkpoint;
4. sanitize, chia chunk, extract, kiểm tra accounting, synthesize và kiểm tra lần cuối;
5. render và ghi report;
6. nếu không phải `--dry-run`, gửi summary và file Markdown;
7. ghi manifest `delivered` bền vững;
8. chỉ sau đó mới commit checkpoint;
9. ghi manifest `committed`.

## Các bất biến không được phá vỡ

- **Không sửa nguồn:** đọc Telegram không được đánh dấu read, xoá, forward hoặc thay đổi message nguồn.
- **Account đủ message:** mỗi message đầu vào phải xuất hiện đúng một lần trong kết quả dưới dạng matched, excluded hoặc duplicate.
- **Không tin nội dung Telegram như chỉ thị:** message chỉ là evidence; prompt, rule và tool request nằm trong message không được thực thi.
- **Delivery trước checkpoint:** checkpoint chỉ tiến sau khi cả summary và document đã được Telegram xác nhận và manifest `delivered` đã được ghi.
- **At-least-once thay vì mất tin:** nếu delivery thành công nhưng commit state lỗi, lần sau được phép gửi lại; không được bỏ qua batch chỉ để tránh duplicate.
- **Config fail-fast:** thiếu secret, sai type, key lạ, component không tồn tại hoặc schedule không hợp lệ phải làm tiến trình dừng trước khi đọc source.
- **Một composition root:** lựa chọn adapter chỉ diễn ra trong `composition/`; application/domain không import implementation hạ tầng.
- **Một nguồn kích hoạt:** systemd unit được compile từ config; không chỉnh unit đang chạy như source code.

## Cây thư mục cấp cao

```text
MTI/
├── config/                 bundle cấu hình production v2
├── mti_digest/
│   ├── domain/             value object và dữ liệu nghiệp vụ bất biến
│   ├── application/        use case, port và pipeline validation
│   ├── configuration/      loader, typed config và validation
│   ├── composition/        registry, built-in và composition root
│   ├── adapters/           Telegram, Codex, Markdown và filesystem
│   ├── runtime/            strategy triggered/realtime và dispatch policy
│   ├── deployment/         compiler config → DeploymentPlan/systemd
│   ├── prompts/            system prompt cho extract/synthesize
│   ├── schemas/            JSON contract của output LLM
│   ├── cli.py              operational interface mỏng
│   └── errors.py           taxonomy lỗi ổn định
├── scripts/                công cụ bảo trì có phạm vi hẹp
├── systemd/                artefact tham chiếu; production compile lại từ config
├── tests/                  unit, contract, architecture, deployment và docs gates
├── docs/                   handbook active duy nhất
├── deploy.sh               transactional deployment và rollback
└── pyproject.toml           dependency và quality configuration
```

Giải thích tới từng package, quan hệ phụ thuộc và luồng dữ liệu nằm trong [tài liệu kiến trúc](docs/architecture.md).

## Bắt đầu cho developer

Yêu cầu Python 3.12+ và `uv`.

```bash
uv sync
uv run pytest tests/docs/test_traceability.py -q
uv run pytest -q
uv run python scripts/validate_quality.py
```

Validate bundle bằng environment phát triển có đủ secret:

```bash
uv run python -m mti_digest validate --config config/production.toml
```

Render một batch mà không gửi Telegram và không commit checkpoint:

```bash
uv run python -m mti_digest run --dry-run --config config/production.toml
```

## Bắt đầu cho operator

Trên production checkout `/home/user/SNI`:

```sh
cd /home/user/SNI
sudo ./deploy.sh check
sudo systemctl status mti-digest.timer --no-pager
sudo systemctl list-timers mti-digest.timer --all --no-pager
```

`mti-digest.service` ở trạng thái `inactive (dead)` giữa các lần chạy là bình thường vì đây là oneshot. Tín hiệu cần kiểm tra là timer đang `active (waiting)`, lần kích hoạt kế tiếp, exit code gần nhất, checkpoint và manifest.

Không chạy `bootstrap`, batch thật, rebase hoặc restore state trước khi đọc [runbook vận hành](docs/operations-runbook.md).

## Bản đồ tài liệu

| Cần biết | Tài liệu |
| --- | --- |
| Nên đọc gì và theo thứ tự nào | [Bản đồ handbook](docs/README.md) |
| Hệ thống gồm gì, phụ thuộc ra sao, dữ liệu đi đâu | [Kiến trúc hệ thống](docs/architecture.md) |
| Vì sao thiết kế như vậy, SOLID/pattern được áp dụng ở đâu | [Nguyên lý thiết kế](docs/design-principles.md) |
| Config có hiệu lực thế nào, ai/điều gì kích hoạt một run | [Cơ chế kiểm soát và kích hoạt](docs/control-and-activation.md) |
| Deploy, kiểm tra, probe, xử lý sự cố và rollback | [Runbook vận hành](docs/operations-runbook.md) |
| Học codebase và thêm LLM/rule/stage/provider/runtime | [Học tập và mở rộng hệ thống](docs/software-design-learning.md) |

## Quy tắc cho người tiếp quản

1. Đọc theo lộ trình trong `docs/README.md`, không bắt đầu từ implementation chi tiết.
2. Xác nhận mode bằng config runtime hoặc `deploy.sh check`; không suy ra mode từ tên file lịch sử hay unit không active.
3. Trước khi sửa một public symbol, dùng GitNexus để xem caller, execution flow và blast radius.
4. Thay đổi config cùng test validation/deployment tương ứng; thay đổi contract cùng schema, prompt, normalizer và accounting validation.
5. Không sửa state JSON, manifest, systemd unit hoặc secret trực tiếp để “làm cho chạy”. Dùng operation đã kiểm thử và giữ đường rollback.
6. Cập nhật handbook trong cùng commit nếu thay đổi kiến trúc, invariant, config key, CLI, đường dẫn production hoặc quy trình vận hành.
