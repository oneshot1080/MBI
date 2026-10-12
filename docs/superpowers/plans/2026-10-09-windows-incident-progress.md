# SDD ledger — plan: docs/superpowers/plans/2026-10-09-windows-incident-improvements.md

> Hồ sơ lịch sử/đề xuất — nhật ký triển khai; chỉ các mục có bằng chứng kiểm thử mới được xem là hoàn thành.

## Setup

- User chọn triển khai tại D:/MTI_LOCAL trên nhánh codex riêng; nhánh: codex/windows-incident-improvements. Không commit các thay đổi có sẵn; không chạy ingestion hoặc ghi database thật.
- Ruling: dùng workspace hiện tại theo lựa chọn của user; không tạo worktree vì sẽ thiếu code chưa commit.
- Pre-flight: task 7/8/11/12 cùng schema, migration tuần tự; task 12 backup cần trước migration, làm phần script trước task 7 rồi nối UI/undo ở task 12. Task 9 baseline bắt buộc trước rollout task 11. Task 8 snapshot/version là đầu vào undo task 12.
- Ruling: matching mới chỉ shadow/compatibility khi chưa có ngưỡng đánh giá đã chốt; đây là rollout gate của plan, không ngầm đổi matching thật.

## Task 1

- RED: tests/test_local_runtime.py: 7 failed / 7 passed (port, NoRealtime, readiness selection).
- GREEN: 14 passed. Launcher giữ realtime=0, validate port, kiểm tra profile đã chọn; PowerShell đợi health và dùng cùng port.
- Còn kiểm chứng PowerShell bằng parser và process fixture; không mở browser thật/khởi động ingestion.

## Bằng chứng triển khai tiếp theo

- Task 1: PowerShell process fixture NoBrowser/NoRealtime/port và invalid port: 2 passed, không chạy backend thật.
- Task 2–3: checkpoint subtype, bootstrap riêng missing, structured worker status, secret redaction, polling Overview. Nhóm runtime/state: 59 passed; frontend build thành công.
- Task 4: profile local path, updater dry-run/manifest/config preservation: 10 passed.
- Task 5: DTO detail, audit lý do, timestamp unknown legacy, published/ingested cho observation mới, fact history và shadow diagnostic.
- Task 6–8: queue phân trang/reason, append-only review, stale candidate guard; sequence unread, preview transaction, audit/redirect. Các test API + SQLite workflow đã pass; chưa apply lên state thật.
- Task 9: snapshot audit thật: MTI 202 incident / 1412 observation (1080 uncertain, 241 nhiều candidate, 226 thiếu identity); SNI 2 / 8; X-MTI-News 0 / 7. Schema thật vẫn 6. Báo cáo số đếm trong reports/incident-improvements; không commit nội dung nguồn. Sáu mẫu synthetic có nhãn mục tiêu; mẫu thực tế người vận hành gán nhãn: 0.
- Task 10–11: policy warning không reject config cũ; typed evidence trong shadow, optional fact_id/supersedes/retracts qua schema/parser/store/detail. Ruling: rollout matcher mới giữ đóng vì chưa có ngưỡng/mẫu thực tế đã review; không tự merge/backfill lịch sử.
- Task 12: online backup hash/integrity/foreign-key + verify restore; offline restore giữ previous backup, Console/run lock + SQLite writer guard; undo snapshot targeted/stale guard. Job shutdown đợi task xong trước nhả Console lock.
- Task 13: SQL selection cho severity/latest/date/unread + keyset, chỉ hydrate trang. Queue count/filter/pagination trong SQL, chỉ tính candidate snapshot cho trang trả. Ruling: search nội dung dựng từ nhiều field giữ fallback cũ; tránh đổi semantics hoặc thêm cache DB khi chưa đo lợi ích.
- Full suite lần đầu: 738 passed / 1 skipped / 4 failed. Hai mock API chưa cách ly DB thật; hai test runbook còn kỳ vọng Linux. Đã sửa fixture và docs; cần suite cuối sau review.
- Ruling: không commit trong lượt này; workspace có nhiều thay đổi trước task. Không chạy ingestion/publisher hoặc migration trên state thật khi kiểm thử.

## Bàn giao cuối — 2026-10-10

- Full suite cuối: **755 passed, 1 skipped** (Python 3.14, 157.47s); nhóm workflow/API/domain/runtime/launcher/docs chạy lại bằng Python 3.12 trong `.venv`: **48 passed**. Log: reports/incident-improvements/pytest-final.log. Một test skipped giữ theo điều kiện môi trường của suite.
- Frontend `tsc && vite build` thành công. Ruff các module workflow/query/backup/quality/runtime/launcher mới và regression tests: pass. Không tuyên bố lint toàn workspace sạch: các hàm merge/split/candidates cũ vẫn có complexity vượt ngưỡng; workspace còn lỗi whitespace có sẵn.
- Review độc lập phát hiện ba Important; regression RED rồi GREEN: sequence chụp trước detail để cập nhật chưa hiển thị còn unread; review create tái sử dụng repository trên cùng transaction, giữ indexes/rule ownership/semantic; unknown_fact không giới hạn duplicate. Review lại: không còn Important/Critical trong các sửa này.
- Task 4 hoàn thiện providers của profile Windows mới: session/channel placeholders theo profile, Codex runtime dưới data/providers/codex; cấu hình custom vẫn được áp sau defaults. Task 10 editor hiển thị warning ngay trên draft trước khi lưu.
- Task 12 backup API gồm state và jobs, mỗi DB có manifest và verify restore riêng; offline restore jobs dùng profile đặc biệt admin-jobs tại data/admin/jobs.sqlite. Không có snapshot nguyên tử xuyên DB; session/secret không thuộc backup này.
- Browser QA dùng server fixture 127.0.0.1:8615 và state schema 7 riêng: Overview báo realtime tắt, feed/detail mở được, review panel/reason/disabled controls hiển thị đúng. Không chạy provider/ingestion; server và tab QA đã dừng.
- Benchmark trên bản sao dữ liệu thật (median 3 lần): MTI 202 incidents, full cards 73.57ms; SQL trang 12 mục 6.04ms + hydrate 10.86ms; queue 18.66ms; semantic fallback 15.67ms. SNI 2 incidents và X-MTI-News 0 incidents cũng đo; registry nhỏ không nhất thiết nhanh hơn sau overhead SQL. Severity parity khớp mọi bucket ở cả ba profile. Báo cáo: reports/incident-improvements/benchmark.json. Search giữ fallback để bảo toàn contract, chưa tối ưu semantic vì chưa là bottleneck cần thay kiến trúc.
- Migration thử trên snapshot cả ba DB lên 7 giữ nguyên toàn bộ rows checkpoint/outbox/receipts. Kiểm tra read-only cuối DB thật: mti version6/checkpoint70505/202 incidents/1412 observations; sni version6/checkpoint203518/2/8; x-mti-news version6/checkpoint8590/0/7.
- GitNexus index cuối: 5766 nodes/11941 edges. detect_changes MCP trả đủ 427 changed symbols và 91 affected processes, không partial/truncated. Risk CRITICAL của **toàn workspace gồm thay đổi có sẵn**, không phải kết luận clean cho riêng task; lưu đầy đủ reports/incident-improvements/gitnexus-changes-full.json. Không commit gộp.
- Gate còn mở của task 9/11: mẫu thật được người vận hành gán nhãn = 0; chưa đo false merge/false split/bỏ sót update trên mẫu thật, chưa chốt ngưỡng, chưa rollout matching/backfill. Sáu mẫu synthetic chỉ chứng minh contract, không chứng minh accuracy thực tế. Cần giữ shadow cho tới khi đạt gate kế hoạch.

## Deploy thực tế — 2026-10-12

- User yêu cầu đưa vào vận hành; scope: Windows local, Console loopback và realtime mti theo cấu hình hiện có. Không bật các profile disabled hoặc matcher shadow mới thành enforce.
- Preflight không có runtime đang chạy; readiness mti sạch, analyzer có sẵn, integrity ba DB ok, outbox không có row pending. Frontend build mới thành công.
- Backup bằng SQLite backup API cho mti/sni/x-mti-news và jobs, mỗi file có hash/manifest, restore thử vào path mới. Code/config snapshot lưu cùng đợt; không lưu .env vào archive. Directory: data/admin/deployments/20261012T120958; deployment.json có bằng chứng và latest.txt chỉ tới đợt này.
- Migration thật dưới Console lock và đúng runtime.lock_directory/run.lock: cả ba DB lên 7, đối chiếu nguyên vẹn checkpoint/incidents/observations/revisions/outbox/receipts trước mở worker. MTI checkpoint70505, SNI203518, X8590 tại mốc migration.
- Windows từ chối Start-Process cho cả PowerShell và Python (Access denied). Hai test launcher subprocess cũng bị WinError5; 24 test còn lại pass. Ruling: dùng entrypoint Python 3.12 qua runpy trong terminal Codex đang hoạt động; không tự thiết lập Windows service/Task Scheduler hay nới quyền bảo mật.
- Console bind127.0.0.1:8501, PID1624/session59096; health/frontend/API feed/review cả ba profile HTTP200. Worker mti running/listening không có error/retry. Catch-up thật đã đưa số incident MTI từ202 lên211; chi tiết checkpoint/count/outbox tại mốc kiểm tra trong deployment.json. Không ép gửi một tin thử riêng.
- Phát hiện restore guard dùng database.parent/run.lock khác lock thật ở runtime.lock_directory. Impact LOW: main CLI và tests, 0 process graph; regression RED (restore không từ chối lock), sửa dùng runtime lock_directory có validate data root, GREEN25 tests và lint pass. Chỉ sửa script restore/tests, không thay module runtime đang chạy.
- Chạy theo phiên; chưa cài tự khởi động Windows. Backup từng DB không nguyên tử toàn hệ thống. Muốn restore phải dừng runtime/CLI writers trước; không ghi đè state đang hoạt động.
