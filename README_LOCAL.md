# Thiết lập MTI_LOCAL trên Windows

MTI_LOCAL chạy native tại `D:/MTI_LOCAL`, dữ liệu riêng dưới `data/`. Đây là hệ thống local hiện hành, không chỉ là fallback khi server khác mất kết nối. Xem [README](README.md) và [runbook](docs/operations-runbook.md).

## Cài đặt

```powershell
Set-Location D:\MTI_LOCAL
uv sync --group dev
```

Nếu chưa có `.env`, copy `.env.example` rồi điền provider values trên máy. Không in/commit thông tin xác thực. `mti` dùng Codex; `sni`/`x-mti-news` chọn Agy nhưng đang disabled.

Runtime paths hiện là absolute `D:/MTI_LOCAL/data/...`. Khi đổi vị trí checkout, sửa paths tương ứng; `prepare_local_environment` còn yêu cầu tên root là `MTI_LOCAL`.

## Dữ liệu và session

Tiếp tục dùng dữ liệu local đã tồn tại. Import snapshot là bước seed tùy chọn, không yêu cầu server production hoặc SSH.

```text
D:/MBI_SNAPSHOT/
├── mti/mti-state.sqlite
├── mti/telegram.session
├── sni/sni-state.sqlite
├── sni/telegram.session
├── x-mti-news/state.sqlite
└── x-mti-news/telegram.session
```

```powershell
.\Setup-Local.ps1 -Snapshot D:\MBI_SNAPSHOT
```

Script cần state cả ba profile; `-SessionFile` dùng một session nguồn để copy thành file riêng. Dừng writers và backup trước `-Replace`. Script copy file, không dùng online backup; snapshot đầu vào phải nhất quán, không copy riêng DB có WAL chưa checkpoint.

Nếu chưa có session, cần đăng nhập Telegram bằng tooling riêng; launcher không tạo credentials. Khi checkpoint chưa khởi tạo, realtime bootstrap tại message mới nhất, bỏ qua backlog cũ. Lỗi lock/corruption/permission không kích hoạt bootstrap.

## Chạy

```powershell
.\Start-MBI.ps1 -Profile mti -NoBrowser
```

Mở `http://127.0.0.1:8501`. `-Profile mti,sni` chỉ khởi SNI nếu enabled và đủ config/session. Đóng browser không dừng Python; Ctrl+C dừng phiên.

`-NoRealtime` mở Console không bật listener. `MBI_PORT` được kiểm tra và dùng chung cho API/browser. Missing `.env` fatal; thiếu DB/session/config của profile đã chọn chỉ warning và không chứng minh profile có thể xử lý tin.

## Cập nhật source thủ công

```powershell
.\Update-From-MTI.ps1 -Source D:\MTI
```

Script từ chối destination dirty. Nó không xóa file và không copy `data`, `secrets`, `.env`, `.git`, `.venv`, reports; mọi `runtime.toml`/`providers.toml` trong config được giữ lại.

Dùng `--dry-run` để xem manifest copy/unchanged/conflict trước cập nhật. Config đã tồn tại được giữ; runtime/providers/platform không tự copy. Script có copy docs, README_LOCAL và launcher; config conflict cần đối chiếu/lựa chọn thủ công. Không xóa file dư tự động.

## Quan hệ với môi trường khác

Không có automatic state replication hoặc pull/push. Snapshot chỉ là seed tại một mốc; checkpoint/receipt không tự reconcile giữa các bản MBI. “Local/offline” không tắt Telegram publisher hay thay analyzer bằng mô hình hoàn toàn không mạng.
