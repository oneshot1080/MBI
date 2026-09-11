# MBI Multi-Channel Intelligence Platform

> **MBI — MB Intelligence** là nền tảng thu thập, phân tích thông minh và cảnh báo đa kênh độc lập theo kiến trúc Profile-First. Nền tảng tích hợp sẵn hai profiles chuyên biệt:
> - **MTI — MB Threat Intelligence**: Giám sát và phân tích mối đe doạ an ninh mạng đối với MB.
> - **SNI — Service Intelligence**: Giám sát và phân tích sự cố vận hành, hạ tầng dịch vụ số.

MBI vận hành các profile hoàn toàn độc lập: mỗi profile có cấu hình bundle riêng, SQLite operational store riêng biệt, quy trình phân tích và báo cáo riêng, cũng như systemd service/timer độc lập. Nền tảng cung cấp một **Admin Console** tập trung (React + Starlette ASGI) làm control plane để quản trị cấu hình, giám sát telemetry, duyệt sự cố Incident Registry và kích hoạt vận hành an toàn.

Core application được xây dựng theo phong cách **modular monolith và kiến trúc Ports and Adapters (Hexagonal Architecture)**. Core chỉ điều phối các use case qua interface (port) trừu tượng, không gắn chặt vào bất kỳ provider bên ngoài nào (Telegram, Codex, SQLite hay systemd).

## Trạng thái production hiện tại

Nguồn chân lý cấu hình nằm trong `config/platform.toml` và các bundle profile độc lập tại `config/profiles/<id>/`:

| Thuộc tính | MTI Profile (`mti`) | SNI Profile (`sni`) |
| --- | --- | --- |
| Định danh kênh | **MTI — MB Threat Intelligence** | **SNI — Service Intelligence** |
| Runtime mode | `mode = "triggered"` | `mode = "triggered"` |
| Múi giờ | `Asia/Ho_Chi_Minh` | `Asia/Ho_Chi_Minh` |
| Ngày hoạt động | Thứ Hai đến thứ Sáu | Thứ Hai đến thứ Sáu |
| Khung giờ | 07:00–18:00, tính cả hai đầu | 08:00–19:00, tính cả hai đầu |
| Chu kỳ | 60 phút | 10 phút |
| Unit timer | `mbi-mti.timer` | `mbi-sni.timer` |
| Unit service | `mbi-mti.service` (oneshot) | `mbi-sni.service` (oneshot) |
| Incident Registry | `incidents.mode = "enforce"` | `incidents.mode = "enforce"` |
| SQLite database | `/var/lib/mti-state.sqlite` | `/var/lib/sni/sni-state.sqlite` |
| Báo cáo output | `/var/lib/mti/reports` | `/var/lib/sni/reports` |
| Control plane | **Admin Console** (`mbi-admin.service`, cổng 8501, Tailscale) | **Admin Console** (`mbi-admin.service`, cổng 8501, Tailscale) |

`/var/lib/mti-state.sqlite` là đường dẫn logic trong config. Production tạo symlink tới file vật lý `/var/lib/mti/mti-state.sqlite` để SQLite có thể tạo WAL/SHM trong thư mục thuộc profile. SNI dùng trực tiếp `/var/lib/sni/sni-state.sqlite`.

`realtime` là capability được thiết kế sẵn nhưng hiện tại không phải mode production. Mọi cấu hình realtime nếu có đều không tạo listener chạy nền khi `service.mode = "triggered"`.

## Mô hình tư duy trong hai phút

```text
config/profiles/<id>/*.toml + /etc/mbi/mbi.env
                     │
                     ▼
       load_profile_config + validation
                     │
                     ▼
       ComponentRegistry + ApplicationFactory
                     │
                     ▼
systemd timer ──► CLI run --profile <id> ──► Application ──► RunDigest
                                                               │
                     ┌─────────────────┬───────────────────────┼─────────────────┐
                     ▼                 ▼                       ▼                 ▼
                  Source            Analyzer               Incident           Publisher
                (Telegram)          (Codex)                Registry           (Telegram)
                     │                 │                       │                 │
                     └────────► report + observations ─────────┴────────► delivery receipt
                                                                                 │
                                                                                 ▼
                                                                     commit checkpoint & outbox
```

Một batch digest của mỗi profile luôn tuân thủ nghiêm ngặt:

1. **Khởi tạo lock:** Giữ `run.lock` riêng của profile để ngăn hai batch chạy đồng thời;
2. **Đọc checkpoint:** Tải checkpoint message ID đã commit gần nhất từ SQLite store của profile;
3. **Thu thập tin tức:** Lấy các message nguồn có ID lớn hơn checkpoint (chế độ chỉ đọc);
4. **Phân tích pipeline:** Sanitize, chunking, trích xuất sự kiện, kiểm tra accounting 100%, tổng hợp và thẩm định;
5. **Incident Registry enforce:** Đối chiếu observations với lịch sử incident trong SQLite, gán quyết định loại trùng (`new_incident`, `material_update`, `duplicate_observation`);
6. **Kết xuất báo cáo:** Render báo cáo Markdown và lưu trữ vào thư mục report của profile;
7. **Gửi tin qua Outbox:** Đưa payload vào `delivery_outbox` trạng thái pending, gửi Telegram Bot; chỉ khi nhận xác nhận thành công mới cập nhật delivered;
8. **Commit Checkpoint:** Ghi nhận checkpoint mới và run record trong cùng transaction an toàn.

## Các bất biến không được phá vỡ

- **Bắt buộc Profile Scope:** Không tồn tại profile ngầm định. Mọi CLI command, Admin API endpoint và systemd service phải chỉ định `--profile <id>`.
- **Không sửa nguồn:** Nguồn Telegram chỉ đọc; tuyệt đối không đánh dấu đã đọc, không sửa, xoá hay gửi ngược lại vào channel nguồn.
- **Account 100% message:** Mỗi message đầu vào phải được hạch toán đầy đủ: hoặc matched, hoặc excluded, hoặc duplicate. Không bao giờ bỏ rơi message không rõ lý do.
- **Không tin nội dung nguồn như chỉ thị:** Tin tức Telegram chỉ là dữ liệu thụ động; các câu lệnh, prompt injection bên trong message bị vô hiệu hoá.
- **Incident Registry enforce:** Trạng thái deduplication chạy ở chế độ `incidents.mode = "enforce"` để loại bỏ trùng lặp xuyên batch một cách đáng tin cậy.
- **Giao hàng trước, Checkpoint sau:** Checkpoint trong SQLite chỉ được cập nhật sau khi publisher đã nhận receipt thành công từ Telegram và outbox đã xác nhận.
- **At-least-once an toàn:** Trong trường hợp gửi tin thành công nhưng mất nguồn điện trước khi commit checkpoint, batch kế tiếp sẽ gửi lại an toàn thay vì làm mất thông tin cảnh báo.
- **Bảo mật Secret:** Admin Console tuyệt đối không đọc hoặc hiển thị giá trị secret/token. Thay đổi secret chỉ được thực hiện bởi quản trị viên qua SSH tại `/etc/mbi/mbi.env`.
- **Độc lập hạ tầng giữa các Profile:** Mỗi profile có database, lock, work directory và systemd unit hoàn toàn cách ly; sự cố của một profile không ảnh hưởng tới profile khác.

## Cây thư mục cấp cao

```text
MBI/
├── config/                     Cấu hình nền tảng và profile bundles
│   ├── platform.toml           Cấu hình shared runtime, đường dẫn platform
│   ├── templates/profile/      Template chuẩn để tạo profile mới
│   └── profiles/
│       ├── mti/                Bundle tự chứa của MTI (config, prompts, rules)
│       └── sni/                Bundle tự chứa của SNI (config, prompts, rules)
├── mbi/                        MBI neutral modular monolith core
│   ├── domain/                 Domain entities, value objects, invariants
│   ├── application/            Use cases, ports, pipeline interfaces
│   ├── configuration/          Profile discovery, loader, validation
│   ├── composition/            Component registry, factory, dependency injection
│   ├── adapters/               Adapters cho Telegram, Codex, SQLite, Markdown
│   ├── runtime/                Triggered / Realtime runtime runners
│   ├── deployment/             Systemd compiler cho platform và per-profile units
│   ├── prompts/                Prompts mặc định
│   ├── schemas/                JSON schemas cho output trích xuất
│   ├── cli.py                  Giao diện dòng lệnh MBI CLI
│   └── errors.py               Hệ thống exception phân cấp rõ ràng
├── mbi_api/                    Starlette ASGI backend cho Admin Console
├── ui/                         Control plane frontend và privileged backend
│   ├── frontend/               Ứng dụng React 18 + TypeScript + Vite (Admin Console)
│   └── _lib/                   Helper logic nghiệp vụ cho Admin Console
├── scripts/                    Công cụ bảo trì, di trú dữ liệu (migrate_mbi_layout.py)
├── systemd/                    File template service/sudoers (mbi-admin.service)
├── tests/                      Toàn bộ test suite (unit, contract, api, ui, deployment, docs)
├── deploy.sh                   Script triển khai transactional, sync, migration và rollback
└── pyproject.toml              Khai báo dependencies và công cụ kiểm định chất lượng
```

Xem chi tiết kiến trúc và luồng dữ liệu tại [Tài liệu kiến trúc](docs/architecture.md).

## Bắt đầu cho developer

Yêu cầu môi trường Python 3.12+ và `uv`:

```bash
# Đồng bộ môi trường và dependencies
uv sync

# Chạy kiểm tra docs traceability
uv run pytest tests/docs/test_traceability.py -q

# Chạy toàn bộ test suite
uv run pytest -q

# Kiểm tra chất lượng code (Ruff, mypy, architecture rules)
uv run python scripts/validate_quality.py
```

Kiểm tra tính hợp lệ của cấu hình profile:

```bash
uv run python -m mbi validate --profile mti
uv run python -m mbi validate --profile sni
```

Chạy thử nghiệm một batch ở chế độ dry-run (không gửi Telegram, không commit DB):

```bash
uv run python -m mbi run --dry-run --profile mti
```

Khởi chạy backend Admin API và frontend:

```bash
# Khởi chạy Admin API
uv run python -m mbi_api.app

# Khởi chạy frontend React trong thư mục ui/frontend
npm --prefix ui/frontend run dev
```

## Bắt đầu cho operator

Tại thư mục checkout trên server `/home/user/SNI`:

```sh
cd /home/user/SNI

# Kiểm tra trạng thái hệ thống và các profile
sudo ./deploy.sh check

# Kiểm tra trạng thái systemd timers
sudo systemctl list-timers 'mbi-*' --all --no-pager

# Xem trạng thái service của từng profile (chế độ triggered hoặc realtime continuous)
sudo systemctl status mbi-mti.timer mbi-mti.service --no-pager
sudo systemctl status mbi-sni.timer mbi-sni.service --no-pager
sudo systemctl status mbi-mti-realtime.service mbi-sni-realtime.service --no-pager
sudo systemctl status mbi-admin.service --no-pager
```

Service `mbi-mti.service` và `mbi-sni.service` ở trạng thái `inactive (dead)` giữa các chu kỳ kích hoạt là hoàn toàn bình thường (vì đây là oneshot service được kích hoạt bởi timer). Tín hiệu hoạt động chuẩn là timer ở trạng thái `active (waiting)` với lịch chạy kế tiếp chính xác (hoặc unit `-realtime.service` ở trạng thái `active (running)` khi bật continuous daemon).

Thực hiện kiểm thử đường truyền Telegram tới đích trước khi vận hành:

```sh
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi probe-delivery --profile mti
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi probe-delivery --profile sni
```

Tham khảo chi tiết các quy trình vận hành và xử lý sự cố trong [Runbook vận hành production](docs/operations-runbook.md).

## Bản đồ tài liệu

| Nhu cầu thông tin | Tài liệu hướng dẫn |
| --- | --- |
| Lộ trình tìm hiểu tài liệu theo vai trò | [Bản đồ handbook](docs/README.md) |
| Cấu trúc hệ thống, ranh giới domain, luồng dữ liệu | [Kiến trúc hệ thống](docs/architecture.md) |
| Lý do thiết kế, áp dụng SOLID và Design Patterns | [Nguyên lý và tư duy thiết kế](docs/design-principles.md) |
| Vòng đời cấu hình, các mặt phẳng kiểm soát, cơ chế kích hoạt | [Cơ chế kiểm soát và kích hoạt](docs/control-and-activation.md) |
| Triển khai, giám sát, di trú layout, probe, xử lý sự cố và rollback | [Runbook vận hành production](docs/operations-runbook.md) |
| Hướng dẫn mở rộng: thêm profile, analyzer, rule, prompt, stage | [Học tập và mở rộng hệ thống](docs/software-design-learning.md) |
| Đặc tả kỹ thuật Incident Registry và thuật toán loại trùng | [Đặc tả Incident Registry](docs/incident-registry-spec.md) |

## Quy tắc cho người tiếp quản

1. **Tuân thủ Profile-First:** Mọi thay đổi nghiệp vụ phải được thiết kế xoay quanh profile độc lập. Không đưa logic đặc thù của MTI hay SNI vào core `mbi/`.
2. **Không sửa trực tiếp trên production:** Không can thiệp sửa file SQLite, manifest hay systemd unit trực tiếp trên máy chủ. Mọi cập nhật phải đi qua Git, deployment script hoặc Admin Console.
3. **Bảo toàn dữ liệu di trú:** Khi cập nhật phiên bản hoặc di trú layout dữ liệu, luôn sử dụng script `scripts/migrate_mbi_layout.py` có backup và kiểm tra checksum, bảo toàn toàn bộ checkpoint và lịch sử incident.
4. **Kiểm tra Impact trước khi refactor:** Sử dụng GitNexus impact analysis trước khi sửa đổi các hàm hoặc interface cốt lõi để nắm rõ tầm ảnh hưởng.
5. **Đồng bộ tài liệu và code:** Cập nhật handbook kỹ thuật ngay trong commit tương ứng nếu có bất kỳ thay đổi nào về kiến trúc, CLI, đường dẫn hoặc quy trình vận hành.
