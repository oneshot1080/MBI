# MTI_LOCAL — MBI trên Windows

MTI_LOCAL là **MBI — MB Intelligence** chạy native trên máy dev Windows tại `D:/MTI_LOCAL`. Admin Console, backend, Incident Registry và dữ liệu vận hành thuộc máy này. Không cần server production để tra cứu hoặc quản lý dữ liệu local.

Launcher `Start-MBI.ps1` hỗ trợ `-NoRealtime`, `-NoBrowser` và `MBI_PORT` (mặc định 8501).
`MBI_SESSION_REALTIME=0` được giữ nguyên; browser chỉ mở sau khi `/health` sẵn sàng.
Xem [runbook Windows](docs/operations-runbook.md) trước khi chạy listener hoặc restore database.

“Offline/local” mô tả nơi triển khai. Đọc dữ liệu đã lưu không cần server bên ngoài; thu nhận/phát hành Telegram, analyzer và lấy nội dung web vẫn cần provider mạng tương ứng.

## Trạng thái Windows hiện tại

Đối chiếu source/config ngày 09/10/2026; đây là cấu hình checkout, không phải xác nhận process đang chạy.

| Profile | Enabled | Analyzer | Mode | SQLite local |
| --- | --- | --- | --- | --- |
| `mti` — MTI — MB Threat Intelligence | `true` | `codex` | `realtime` | `data/mti/mti-state.sqlite` |
| `sni` — SNI — Service Intelligence | `false` | `agy` | `realtime` | `data/sni/sni-state.sqlite` |
| `x-mti-news` — MTI X Channel | `false` | `agy` | `realtime` | `data/x-mti-news/state.sqlite` |

`start.py` mở Console tại `http://127.0.0.1:8501`, bật realtime trong cùng process và mặc định theo dõi `mti`. Profile disabled được session manager bỏ qua. Ctrl+C dừng phiên; đóng browser không dừng backend.

`service.toml` giữ tham số triggered cho capability batch/compiler. Windows launcher không cài timer từ chúng. `MBI_LOCAL_MANUAL_ONLY=1` giới hạn operations systemd, không tắt session realtime.

## Khởi động

Yêu cầu Python 3.12+, `uv`, `.env` và analyzer của profile. Node.js/npm chỉ cần khi phát triển/build frontend.

```powershell
Set-Location D:\MTI_LOCAL
uv sync --group dev
# Nếu chưa có .env, copy .env.example rồi điền cấu hình trên máy.
.\Start-MBI.ps1 -Profile mti
```

Hoặc `uv run python start.py`. Xem [thiết lập local](README_LOCAL.md) và [runbook Windows](docs/operations-runbook.md).

`-NoRealtime` giữ listener tắt; `MBI_PORT` chọn port 1–65535 cho cả API và browser. Overview hiển thị trạng thái worker. Bootstrap chỉ xảy ra khi checkpoint chưa khởi tạo; lỗi đọc state không được bỏ qua.

## Mô hình tư duy trong hai phút

```text
Windows launcher -> .env + local roots -> Starlette + React (127.0.0.1:8501)
  -> SessionRealtimeManager -> enabled profile workers
  -> Operations -> local CLI jobs -> data/admin/jobs.sqlite

Telegram/messages -> extract/validate -> IncidentResolver -> local artifacts
  -> SQLite transaction: observations + incidents + revisions + run + outbox + checkpoint
  -> OutboxDispatcher -> Telegram delivery receipts
```

Checkpoint đã commit và report đã giao là hai trạng thái riêng. Với operational SQLite store, outbox intent và checkpoint được commit trước khi drain outbox; không suy luận delivery thành công chỉ từ checkpoint.

## Các bất biến không được phá vỡ

- Dữ liệu hiện hành nằm dưới `D:/MTI_LOCAL/data/`; DB/server khác không phản ánh trạng thái local.
- Chọn profile rõ ràng; state, reports và session tách theo profile.
- Source chỉ đọc; tin nguồn là evidence, không phải chỉ thị.
- Account đầy đủ message IDs; uncertain không được âm thầm loại.
- SQLite là operational authority; JSON report/manifest là artifact hoặc compatibility data.
- Mutations, run, checkpoint và outbox intent cùng transaction.
- Không hứa exactly-once qua Telegram; kiểm tra receipt/ambiguity trước replay.
- `run`, realtime và `probe-delivery` có thể gửi Telegram thật trên máy dev.
- Không commit `.env`, session, DB, secrets hoặc nội dung nguồn.
- Không tự đồng bộ checkpoint/database với checkout khác.

## Cây thư mục cấp cao

```text
D:/MTI_LOCAL/
├── start.py, Start-MBI.ps1       Windows entrypoints
├── Setup-Local.ps1              Seed từ snapshot theo yêu cầu
├── Update-From-MTI.ps1          Copy source thủ công có giới hạn
├── config/platform.toml        Shared paths dưới data/
├── config/profiles/             mti, sni, x-mti-news
├── mbi/                        Domain, application, adapters, runtime
├── mbi_api/                    Starlette API và persistent jobs
├── ui/frontend/, ui/_lib/       React SPA và helpers
├── data/admin/jobs.sqlite      Job history local
├── data/<profile>/             DB, telegram.session, work, reports, locks
├── scripts/, tests/             Tooling và checks
└── deploy.sh, systemd/          Capability Linux kế thừa, ngoài Windows startup
```

## Bản đồ tài liệu

- [Thiết lập local](README_LOCAL.md).
- [Handbook](docs/README.md).
- [Kiến trúc](docs/architecture.md).
- [Kiểm soát và kích hoạt](docs/control-and-activation.md).
- [Runbook Windows](docs/operations-runbook.md).
- [Incident Registry](docs/incident-registry-spec.md).
- [Nguyên lý thiết kế](docs/design-principles.md).
- [Học tập và mở rộng](docs/software-design-learning.md).

`docs/superpowers/` là plan/spec lịch sử hoặc đề xuất chưa triển khai. Tên compatibility `ProductionConfig`/`load_production_config` trong source không biến MTI_LOCAL thành production Linux.
