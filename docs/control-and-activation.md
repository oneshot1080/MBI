# Cơ chế kiểm soát và kích hoạt

## 1. Trạng thái Windows hiện tại

MTI_LOCAL chạy tại `D:/MTI_LOCAL`; Console `127.0.0.1:8501`. start.py bật session realtime cho mti mặc định; mti enabled, sni/x-mti-news disabled; cả ba mode realtime. Cấu hình là ý định, worker status mới phản ánh process thực tế.

`MBI_LOCAL_MANUAL_ONLY=1` loại operations systemd và trả timer list rỗng, không tắt session listener. Launcher không cài timer Windows hay service tự khởi động.

## 2. Các mặt phẳng kiểm soát

### 2.1 Configuration control

Platform TOML giữ shared paths; bundle `config/profiles/<id>/` giữ metadata/runtime/service/components/providers/rules/prompts/schemas. Environment có sẵn ưu tiên hơn `.env` được launcher nạp.

### 2.2 Profile control

Metadata enabled quyết định skip profile; `MBI_REALTIME_PROFILES` chọn danh sách khi startup, mặc định mti. Enable qua UI không tự tạo task mới trong manager đã dựng; restart để áp dụng một cách xác định.

### 2.3 Runtime control

SessionRealtimeManager giữ worker tasks; RealtimeRuntime xử lý catch-up/listen/dispatch. CLI run là one-shot. `service.trigger` không tự cài lịch Windows.

### 2.4 Activation control

Lưu cấu hình và kích hoạt runtime là hai thao tác. Restart áp dụng provider/runtime config mới; một số analysis policies load theo chunk nhưng không mặc định mọi field hot-reload.

Helper Scheduled/Immediate/compiler Linux còn trong source. Không dùng deploy/systemctl làm hướng dẫn local. `-NoRealtime` chưa hoạt động vì start.py ghi đè biến môi trường; runbook có Console-only.

### 2.5 State control

SQLite profile lưu checkpoint/observations/incidents/snapshots/outbox; jobs.sqlite chỉ là job history. Không dùng report file hoặc job status thay receipt.

### 2.6 Operator control

Operations dùng closed registry/profile scope. Run/probe, bootstrap/rebase, merge/split có side effects trên máy dev; đọc impact/help trước khi thao tác dữ liệu.

## 3. Vòng đời config

Load -> validate -> build -> xử lý input -> lưu policy snapshot. API có config/profile transactions; cơ chế Git/audit tùy endpoint/helper. Không mặc định mọi save tạo Git commit, deploy hoặc restart.

Update-From-MTI.ps1 copy source thủ công; giữ runtime/providers nhưng có thể đè platform/components/rules/metadata/README. Xem diff sau copy, không chạy khi destination dirty.

## 4. Cơ chế kích hoạt theo phiên

Launcher đặt profiles rồi gọi start.py; Uvicorn lifespan khởi manager. Disabled/config lỗi được skip hoặc báo error. Worker thử bootstrap khi không đọc được checkpoint; mốc là tin mới nhất, bỏ backlog. Retry 5–60 giây khi còn phiên. Shutdown cancel tasks. Đóng browser không shutdown Python; Ctrl+C/kết thúc process dừng backend.

## 5. Ma trận command và side effect

CLI chạy từ root với profile scope. Launcher tự nạp dotenv; CLI trực tiếp cần environment provider và không mặc định nạp `.env`.

| Command/action | Tác dụng |
| --- | --- |
| `status --profile mti` | Đọc checkpoint/run |
| `incident-status --profile mti` | Đọc incident summaries |
| `incident-show --profile mti --incident-id <id>` | Đọc exact incident |
| `incident-explain --profile mti --message-id <id>` | Đọc decision |
| `validate --profile mti` | Config/tool readiness, không giao report |
| `run --profile mti --dry-run` | Source/analyzer/artifacts; không delivery/checkpoint commit |
| `run --profile mti` | State mutations và có thể gửi Telegram |
| `realtime --profile mti` | Listener riêng; tránh trùng session worker |
| `bootstrap --profile mti` | Ghi checkpoint tin mới nhất, bỏ backlog |
| `probe-delivery --profile mti` | Gửi summary/attachment thật |
| Merge/split | Ghi associations/facts/state |
| Setup-Local.ps1 | Copy seed; Replace ghi đè đích |
| Update-From-MTI.ps1 | Copy allowlist khi Git clean |

Dùng `uv run python -m mbi <command> --help` trước argument; không cần config production entrypoint.

## 6. Lock và concurrency

Mỗi profile có locks/run.lock. File tồn tại không chứng minh lock bị giữ; không xóa để sửa process đang chạy. Tránh listener/maintenance writer trùng profile; manual jobs và realtime dùng runtime/use case chung.

## 7. Transaction và delivery

SQLite commit mutations/run/outbox intent/checkpoint nguyên tử rồi drain. Receipts summary/document riêng; lỗi giao hàng không chứng minh checkpoint chưa tiến. Pending/ambiguous cần đối chiếu trước replay/restore.

## 8. Profile lifecycle qua Admin Console

Workspace có Config/Rules/Incidents/Operations/Reports và delete-preflight. CRUD vẫn có Linux runtime defaults; sửa sang `D:/MTI_LOCAL/data/<id>/...`, chuẩn bị session/provider trước khi chạy. Setup/readiness chỉ tự biết ba profile mặc định. Manager chỉ khởi danh sách chọn lúc startup.

## 9. Manifest như cơ chế kiểm soát trạng thái

Run authoritative ở bảng runs; report artifacts hỗ trợ diagnostics. Job status không thay run receipt. Đối chiếu run ID, message IDs, snapshot hash và outbox.

## 10. Provider và mạng

Không phụ thuộc host production. Telegram source/Bot API/analyzer/scrape có kết nối riêng. Health ok không chứng minh các boundary này đều khỏe.

## 11. Restart và recovery

Dừng phiên/writers liên quan; giữ dữ liệu; sửa file cụ thể rồi restart. Source/config update không đồng bộ DB. Không restore DB cũ chỉ để rollback config.

## 12. Giới hạn launcher

- NoRealtime bị start.py ghi đè; MBI_PORT chưa thay port cố định.
- Readiness warnings không chặn Console nhưng profile có thể lỗi.
- Absolute runtime paths và tên root MTI_LOCAL cần giữ/sửa khi chuyển máy.

## 13. Bằng chứng xác nhận

Health -> API; realtime/status -> workers; metadata -> enabled; job logs -> exit code; DB -> checkpoint/incidents/outbox. Không dùng SSH/systemd/server status để suy luận dữ liệu local.

## 14. Incident mode shadow/enforce và rollback

Mode trong incidents.toml. Shadow giữ decisions nhưng không suppression như enforce; uncertain fail-open. TTL là correlation window, không retention. Đổi mode cần đối chiếu snapshots/delivery; restore theo [runbook](operations-runbook.md).
