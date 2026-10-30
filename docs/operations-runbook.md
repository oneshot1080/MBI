# Runbook vận hành MTI_LOCAL trên Windows

## 1. Phạm vi

`MBI_SESSION_REALTIME=0` hoặc `Start-MBI.ps1 -NoRealtime` mở Console với realtime tắt.
`MBI_PORT` chọn cổng trong khoảng 1–65535 (mặc định 8501); launcher đợi `/health` trước khi mở browser.

Thao tác tại `D:/MTI_LOCAL`, dữ liệu dưới `data/`. Không dùng SSH/deploy.sh/systemd để quản lý phiên Windows. Local không đồng nghĩa không side effect: run/realtime/probe có thể gửi Telegram thật.

## 2. Thiết lập và khởi động

```powershell
Set-Location D:\MTI_LOCAL
uv sync --group dev
.\Start-MBI.ps1 -Profile mti
```

Chuẩn bị `.env` từ `.env.example` nếu chưa có, không ghi đè file đã có. Missing dotenv làm launcher thoát 2; thiếu DB/session/config chỉ warning. mti enabled/Codex; sni/x-mti-news disabled/Agy. Console tại `http://127.0.0.1:8501`; NoBrowser không mở browser. Ctrl+C dừng Python, đóng tab không dừng backend.

### Console-only

Để mở Console không bật listener:

```powershell
.\Start-MBI.ps1 -NoRealtime
```

`MBI_PORT` chọn port 1–65535 cho cả API/browser. Console-only vẫn cho phép manual operations có side effects. Console giữ `data/admin/.console.lock` tới khi worker và job đã dừng; restore offline từ chối khi khóa còn được giữ.

## 3. Kiểm tra sức khoẻ hằng ngày

```powershell
Invoke-RestMethod http://127.0.0.1:8501/health
Invoke-RestMethod http://127.0.0.1:8501/api/realtime/status
Invoke-RestMethod http://127.0.0.1:8501/api/profiles
```

Health chỉ chứng minh API. Manager active không chứng minh worker healthy; xem status/error từng profile. Profile disabled được skip. Nhãn manual-only của profile status là trạng thái systemd control, không là chứng nhận session realtime đã tắt.

Worker `reason` thường gặp: `listening` (khỏe), `analysis_failed` (degraded, thử lại 300→3600 giây), `catch_up_throttled` (đang xử lý tồn đọng theo đợt `max_catch_up_messages`, nghỉ 30 giây giữa đợt), `retrying` (lỗi nguồn 5–60 giây). `catch_up_throttled` không bỏ tin: checkpoint dừng trước phần chưa xử lý.

Telemetry một lượt chạy nằm trong `runs.payload_json` (khóa `telemetry`) và `/api/telemetry` (`last_run`), gồm `codex_invocations`, `analysis_attempts`, `prompt_bytes`, `input_bytes`, `rules_bytes`, `schema_bytes`, `bytes_out`, `duration_ms`.

Đọc DB/checkpoint không cần provider:

```powershell
uv run python -c "import sqlite3; from pathlib import Path; p=Path('data/mti/mti-state.sqlite').resolve(); c=sqlite3.connect(p.as_uri()+'?mode=ro', uri=True); c.execute('PRAGMA query_only=ON'); print('checkpoint:',c.execute('SELECT message_id, updated_at FROM checkpoint').fetchall()); print('decisions:',c.execute('SELECT decision, COUNT(*) FROM observations GROUP BY decision').fetchall()); print('outbox:',c.execute('SELECT status, COUNT(*) FROM delivery_outbox GROUP BY status').fetchall()); c.close()"
```

Không dùng immutable=1 trên DB có WAL hoạt động. Không in session/secrets/raw messages để kiểm tra health.

## 4. Cập nhật code/config

Xem git status/diff và bảo toàn công việc hiện có. Update-From-MTI.ps1 chỉ copy allowlist khi destination clean; giữ runtime/providers nhưng có thể đè platform/metadata/components/rules/README. Không chạy update để sửa docs trong workspace dirty.

Sau sửa, validate/focused tests rồi restart khi đổi provider/runtime. UI source đổi cần build frontend để Console dùng assets mới. Không sửa checkpoint/lock để ép chạy lại.

## 5. Delivery probe

Operations chọn profile và probe khi muốn gửi kiểm tra. probe-delivery gửi summary/attachment thật; đối chiếu đích/receipt/checkpoint. CLI cần environment provider; launcher nạp dotenv, CLI không tự nạp `.env`. Có thể dùng `load_dotenv` trong cùng Python process gọi CLI khi cần.

## 6. Manual jobs và dry-run

Jobs local lưu log/exit code. Đóng tab không hủy job; tắt backend có thể ngắt job. Dry-run có thể đọc source/gọi analyzer/ghi artifact, không giao report/commit checkpoint. Tránh thêm listener riêng cùng profile đang chạy.

```powershell
uv run python -m mbi run --help
uv run python -m mbi incident-explain --help
```

## 7. Đường dẫn state

| Dữ liệu | Path |
| --- | --- |
| MTI | `D:/MTI_LOCAL/data/mti/mti-state.sqlite` |
| SNI | `D:/MTI_LOCAL/data/sni/sni-state.sqlite` |
| X MTI | `D:/MTI_LOCAL/data/x-mti-news/state.sqlite` |
| Jobs | `D:/MTI_LOCAL/data/admin/jobs.sqlite` |
| Session | `data/<profile>/telegram.session` |
| Artifacts/lock | `data/<profile>/work`, `reports`, `locks` |

Runtime TOML xác định paths thực tế. Session và operational DB cùng SQLite nhưng khác schema/trách nhiệm.

## 8. Seed snapshot

Setup-Local.ps1 cần state cả ba profile, session riêng hoặc SessionFile. Seed từ snapshot nhất quán, không tự liên hệ server. Dừng writers/backup trước Replace; script copy file, không reconcile checkpoint/receipts.

## 9. Exit code và hướng chẩn đoán

| Exit code | Boundary |
| --- | --- |
| 0 | CLI thành công theo contract |
| 1 | Lỗi chưa phân loại |
| 10 | Config |
| 20 | State |
| 30 | Source |
| 40 | Analyzer |
| 50 | Validation/accounting |
| 60 | Delivery |
| 75 | Lock đang giữ |

Launcher exit 2 là riêng. Listener error không nhất thiết làm health fail.

## 10. Lỗi config

Kiểm tra bundle/TOML types, absolute local paths, placeholders; không in secret values. Disabled không phải network error. validate kiểm tra typed config/tooling, không chứng minh delivery. Khi missing message ids, xem extraction/schema/prompt; không nới accounting validator để bỏ input.

## 11. Lỗi Telegram/bootstrap

Xem session/path/channel và mạng. Worker chỉ bootstrap khi nhận `CheckpointNotInitialized`; lỗi đọc/lock/corruption không bootstrap. Mốc tin mới nhất bỏ backlog, không có nghĩa đã xử lý lịch sử. Không xóa DB để sửa lỗi mạng. Session authentication cần tooling riêng, không đưa session lên Git.

## 12. Lỗi Codex/Agy/OpenCode

Đối chiếu components.analyzer/providers. Kiểm tra binary bằng Get-Command và cấu hình. Xem artifacts/log đã redact, timeout/schema. Adapter selector không chứng minh binary/provider sẵn sàng.

## 13. Lock/cổng/shutdown

Xác định process giữ cổng 8501, active jobs/workers; dừng đúng phiên, không kill toàn bộ Python. Không xóa lock khi writer sống. Sleep/mất mạng có thể dẫn tới reconnect khi phiên tiếp tục.

## 14. Lỗi state/checkpoint/manifest

Dùng mode=ro trên đúng DB; kiểm tra version/checkpoint/runs/outbox. Không sửa SQLite bằng editor. `clean_roundup_incidents.py` và `execute_merge_duplicates.py` có dữ liệu/IDs hard-code, không phải health check/startup.

Merge/split UI ghi state thật. Review source/facts và backup trước sửa; undo có snapshot và từ chối nếu đã có thay đổi tiếp theo. JSON artifacts không thay DB authority.

## 15. Tra cứu registry

UI có search/severity/timezone/detail/source/merge/split. CLI status/show/explain hỗ trợ state-db để chỉ đúng DB. Số lượng/current facts lấy từ local DB, không docs.

## 16. Outbox/replay

Checkpoint có thể commit trước delivery. Kiểm tra pending/ambiguous, summary/document receipts trước replay. Runtime drain pending theo contract; không rebase/xóa receipts chỉ để retry.

## 17. Retention

Retention TOML quản lý report artifacts; rule TTL là correlation window, không tự xóa incident. Không áp report retention bằng cách xóa data/DB/session/jobs.

## 18. Frontend development

Backend 8501; Vite 5173 proxy API/health tới loopback.

```powershell
Set-Location D:\MTI_LOCAL\ui\frontend
npm ci
npm run dev
# Console dùng dist mới sau build:
npm run build
```

Backend source đổi cần restart; start.py không bật reload.

## 19. Rollback code/config

Lưu công việc hiện có, khôi phục file/commit cụ thể; không reset toàn workspace dirty. Restart áp dụng config. Rollback config không tự yêu cầu DB restore; kiểm tra schema compatibility riêng.

## 20. Backup và restore state

Console → Incidents → “Cần rà soát / Lịch sử thao tác / Backup” có nút Backup state. Backup dùng SQLite backup API, ghi manifest SHA256/schema/checkpoint và verify restore vào thư mục tạm; gồm state của profile và jobs trong hai file riêng, không gồm session/secret. Snapshot các DB riêng không phải một transaction toàn hệ thống. API trả path của cả hai bản sao; jobs nằm trong thư mục backups cạnh jobs.sqlite.

Restore thật chỉ chạy khi đã dừng Console, pipeline và công cụ SQLite bên ngoài. Script giữ bản backup hiện trạng, kiểm tra hash/profile/schema/integrity và từ chối khi Console hoặc run.lock còn hoạt động. Checkpoint/outbox trong bản restore có thể làm phát lại tin:

```powershell
.venv\Scripts\python.exe scripts/restore_local_state.py --profile mti --backup D:\MTI_LOCAL\data\mti\backups\BACKUP.sqlite --confirm-outbox-replay-risk
# Jobs tại đường dẫn local mặc định data/admin/jobs.sqlite, sau khi dừng Console/jobs:
.venv\Scripts\python.exe scripts/restore_local_state.py --profile admin-jobs --backup D:\MTI_LOCAL\data\admin\backups\JOBS-BACKUP.sqlite --confirm-outbox-replay-risk
```

### Workflow và migration schema 7

Schema 7 bổ sung journal thay đổi, read-state local, review audit, operation audit và redirect. Migration additive; lịch sử trước migration coi là đã đọc. Duplicate chỉ đổi last_seen không tạo unread; revision/material fact/manual correction có tạo unread. Mark-read dùng sequence đã xem, nên cập nhật đến sau vẫn chưa đọc.

Review queue có uncertain/nhiều candidate/thiếu identity/fact chưa rõ; xác nhận cần lý do và version. Machine decision/policy snapshot được giữ, thao tác review không publish. Merge/split cần preview rồi confirm; old ID có redirect. Undo chỉ khôi phục các row bị tác động khi chưa có thay đổi mới, không restore toàn DB.

Trước khi mở runtime dùng code mới với state thật: backup, thử migration trên bản sao, đối chiếu checkpoint/outbox/receipt. Lượt triển khai code không tự migrate database thật.

### Matching và bằng chứng rollout

Các lệnh `incident-status` và `incident-explain` trong CLI hiện có giúp đọc audit. Policy có `incidents.mode = "shadow"` hoặc `incidents.mode = "enforce"` phải được kiểm tra theo cấu hình bundle thực tế trước đổi. Shadow identity mới ghi diagnostic trong audit, không thay matching hiện tại. Fact có thể giữ fact_id/supersedes/retracts và evidence; reference chưa giải quyết được được hiển thị rõ, không xoá nguồn cũ.

Gate trước bật thuật toán mới: bộ mẫu người vận hành gán nhãn, so sánh false merge/false split/material update và **zero known false suppression decisions** trên mẫu đã review. Không có mẫu gán nhãn thì accuracy là unknown; suppression rate không chứng minh đúng. Rollback matcher bằng config tương thích; **do not roll operational state back to JSON**.

Audit chỉ đọc snapshot local, xuất số đếm không xuất nội dung nguồn:

```powershell
.venv\Scripts\python.exe scripts/audit_local_incidents.py --database data/mti/mti-state.sqlite --output reports/incident-improvements/mti-baseline.json
```

List không tìm kiếm văn bản dùng SQL filter/sort/keyset và chỉ dựng card trang cần trả. Search văn bản giữ cách dựng nội dung cũ để bảo toàn semantics; chỉ tối ưu thêm khi đo được bottleneck. Chưa dùng vector DB.

SQLite backup API bao gồm dữ liệu committed trong WAL; không copy riêng sqlite đang hoạt động. Backup MTI vào thư mục timestamp mới:

```powershell
uv run python -c "import sqlite3; from datetime import datetime; from pathlib import Path; src=Path('data/mti/mti-state.sqlite').resolve(); out=Path('data/backups')/datetime.now().strftime('%Y%m%d-%H%M%S-%f'); out.mkdir(parents=True); a=sqlite3.connect(src.as_uri()+'?mode=ro', uri=True); b=sqlite3.connect(out/'mti-state.sqlite'); a.backup(b); print(b.execute('PRAGMA integrity_check').fetchone()[0]); b.close(); a.close(); print(out)"
```

Dùng paths tương ứng cho DB khác. Backup từng DB không tạo snapshot nguyên tử toàn profiles/artifacts/sessions; dừng writers khi cần snapshot toàn hệ thống, lưu config/report cùng mốc và bảo vệ session như credential.

Restore: dừng listeners/jobs/CLI, giữ bản hiện tại, kiểm tra backup/schema/integrity, phục hồi đúng DB và WAL/SHM phù hợp. Không để WAL cũ áp vào DB restored; không move/delete khi writer mở. Đối chiếu checkpoint/outbox/receipts để tránh gửi lại. Không có automatic reconciliation với môi trường khác.

## 21. Kiểm tra an toàn

```powershell
uv run pytest tests/docs tests/ui/test_docs.py tests/test_local_runtime.py tests/test_session_realtime.py tests/api/test_local_profile_status.py -q
```

Docs checks không cần listener/analyzer/Telegram/DB writes. deploy.sh/systemd/readiness-privileged tooling là capability Linux kế thừa, ngoài quy trình này.
`config/platform.toml` là inventory nền tảng local; giữ cùng profile config khi sao lưu cấu hình.
