# Kế hoạch cải tiến MTI_LOCAL trên Windows

> **Hồ sơ lịch sử/đề xuất — đã triển khai phần code theo nhật ký bên dưới; các gate chất lượng chưa mở.** Lập ngày 2026-10-09 từ codebase hiện tại. Các hành vi mô tả dưới đây là mục tiêu, không phải tính năng đã có.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chạy đáng tin cậy trên máy dev Windows; giúp người vận hành tìm, hiểu và xử lý sự việc nhanh hơn; cải thiện phân loại mà vẫn bảo toàn dữ liệu.

**Architecture:** Giữ Starlette, React và SQLite theo profile. Tái sử dụng operational transaction, incident audit reader, job runner và màn hình hiện có. Không thêm dịch vụ hay dependency nếu chưa có nhu cầu đo được.

**Tech Stack:** Python, PowerShell, Starlette, SQLite WAL, React/TypeScript/Vite, pytest.

**Spec:** [Hành vi hiện tại của incident registry](../../incident-registry-spec.md), [kiến trúc](../../architecture.md), [runbook Windows](../../operations-runbook.md). Các quyết định thiết kế mới nằm trong kế hoạch này và cần được rà soát trước khi triển khai phần tương ứng.

## Global Constraints

- Chạy trên Windows, bind loopback. Chạy local không có nghĩa các chức năng Telegram, scraping hoặc analyzer đều dùng được khi mất mạng.
- Không sửa dữ liệu thật khi đánh giá; dùng bản sao SQLite nhất quán. Không chạy script merge/cleanup có ID hardcode.
- Giữ tính nguyên tử của incident, checkpoint, run và outbox; không phát lại tin chỉ vì đổi schema hay thay thuật toán.
- Không tự merge lại dữ liệu lịch sử, không bootstrap khi lỗi đọc state, không lấy suppression rate làm bằng chứng matching chính xác.
- Trước mỗi sửa symbol: GitNexus `context` và `impact --direction upstream`; báo HIGH/CRITICAL, xác minh UNKNOWN bằng tìm kiếm bổ sung. Ví dụ `node .gitnexus/run.cjs impact SessionRealtimeManager --direction upstream --repo MTI_LOCAL`.
- Workspace đang có thay đổi từ trước: ghi nhận baseline, không reset/ghi đè/commit chung. Trước commit riêng, chạy `detect-changes --scope all --repo MTI_LOCAL`; xử lý kết quả partial/truncated.
- Migration tăng version theo schema tại thời điểm thực hiện, chạy tuần tự, có fixture nâng cấp và backup trước khi áp dụng. Không giả định downgrade schema tự động an toàn.

## Review Focus

Checkpoint không bị nhảy qua dữ liệu; profile cách ly; lỗi không lộ secret; duplicate không tạo unread giả; thao tác thủ công không xoá audit; undo không ghi đè cập nhật mới; migration không làm đổi outbox/checkpoint.

## Thứ tự và điểm bàn giao

| Đợt | Công việc | Điều kiện bàn giao |
|---|---|---|
| A — Windows và vận hành | 1–4 | Launcher đúng tùy chọn; lỗi state không bootstrap; trạng thái worker rõ; tạo profile và cập nhật source an toàn |
| B — Hiểu và xử lý sự việc | 5–8 | Có giải thích/timeline, review queue, unread đáng tin và preview thao tác |
| C — Chất lượng dữ liệu | 9–11 | Bộ mẫu đánh giá, cảnh báo policy, identity/fact có cấu trúc được thử nghiệm trước rollout |
| D — Khôi phục và tối ưu | 12–13 | Backup/restore kiểm chứng được; undo an toàn; tối ưu truy vấn theo số đo |

Task 9 có thể làm sớm sau đợt A để thu baseline. Task 12 nên làm trước mọi migration ở B/C; giai đoạn đầu có thể dùng backup bằng script, chưa cần UI đầy đủ. Mỗi task là một phần bàn giao riêng; không cần chờ toàn bộ mới sử dụng được.

## Đợt A — Runtime Windows

### Task 1: Sửa launcher và readiness

**Files:** `start.py`, `Start-MBI.ps1`, `mbi/local_runtime.py`, `tests/test_local_runtime.py`, `README_LOCAL.md`.

**Contract:** Môi trường và tùy chọn launcher → cấu hình host/port/realtime/profile đã kiểm tra. Mặc định realtime bật, port 8501; giá trị realtime do người dùng đặt được giữ nguyên. URL browser dùng cùng port với API.

- [x] Chạy graph impact các hàm launcher/runtime trước sửa; rà các caller và test.
- [x] Thêm kiểm thử: realtime=0 không bị ghi đè; port hợp lệ được dùng; port ngoài 1–65535 bị từ chối rõ; profile không chọn thiếu session không chặn profile đã chọn.
- [x] Đọc `MBI_PORT` tại một điểm; sửa default realtime bằng `setdefault`; PowerShell đọc cùng port. Không mở browser trước khi API sẵn sàng; chờ có timeout và báo lỗi.
- [x] Phân biệt readiness của Console và readiness realtime theo profile được chọn. Console vẫn mở được khi một worker thiếu session; worker báo nguyên nhân cụ thể.
- [ ] Kiểm tra PowerShell trực tiếp: `-NoRealtime`, `-NoBrowser`, port khác, profile không tồn tại; cập nhật hướng dẫn.

**Acceptance:** `-NoRealtime` không tạo listener; API/browser khớp port; lỗi profile không che mất Console.

### Task 2: Chỉ bootstrap khi thực sự chưa có checkpoint

**Files:** `mbi/errors.py`, `mbi/adapters/state/checkpoint.py`, `mbi/adapters/state/sqlite_store.py`, `mbi/runtime/session_realtime.py`, caller checkpoint qua GitNexus, `tests/test_session_realtime.py` và tests state hiện có.

**Contract:** Thiếu checkpoint có tín hiệu riêng, đề xuất subtype `CheckpointNotInitialized(StateError)`; các lỗi đọc/lock/corruption tiếp tục là lỗi, không chuyển thành bootstrap.

- [x] Xác minh cả adapter và caller `load_required`/`current_checkpoint`; impact trước sửa.
- [x] Viết test missing → bootstrap đúng một lần; checkpoint có sẵn → không bootstrap; DB locked/corrupt/permission error → không bootstrap, checkpoint không đổi.
- [x] Thay catch rộng tại bootstrap bằng tín hiệu riêng; giữ retry/cancel đúng vòng đời manager. Không nuốt lỗi bằng cách tự tạo DB mới.
- [x] Test stop trong lúc retry và startup lỗi; bổ sung runbook xử lý state lỗi.

**Acceptance:** Không lỗi state nào bị diễn giải là “lần chạy đầu”.

### Task 3: Hiển thị trạng thái worker trên Overview

**Files:** `mbi/runtime/session_realtime.py`, `mbi_api/app.py`, `ui/frontend/src/api.ts`, `types.ts`, `App.tsx`, `pages/OverviewPage.tsx`, `tests/test_session_realtime.py`, `tests/api/test_mbi_api.py`.

**Contract:** Mở rộng `/api/realtime/status` tương thích field hiện có; thêm nguyên nhân trạng thái, lần lỗi gần nhất và thời điểm retry nếu có. UI phân biệt API sống, worker đang chạy, profile disabled và realtime bị tắt.

- [x] Dùng trạng thái có cấu trúc; không parse chuỗi `(retrying...)` trên frontend; sanitize lỗi trước trả API.
- [x] Thêm type/API client và polling nhẹ khi Overview mở, cleanup khi unmount; hiển thị lỗi fetch như mất kết nối, không giả trạng thái stopped.
- [ ] Kiểm thử contract khi manager vắng mặt, disabled, retry, stopped và shutdown; kiểm tra keyboard/độ tương phản trạng thái UI.

**Acceptance:** Người dùng biết profile nào đang nhận tin và vì sao profile khác không chạy; không cần đọc terminal.

### Task 4: Tạo profile và cập nhật source đúng Windows

**Files:** `mbi_api/profile_transactions.py`, `mbi/local_runtime.py`, `scripts/update_local_source.py`, `tests/api/test_profile_transactions.py`, `tests/test_local_source_update.py`, `tests/test_local_runtime.py`.

- [x] Impact `ProfileConfigTransaction`, hàm tạo profile và `sync_local_source`; kiểm tra caller Linux kế thừa trước thay default.
- [x] Profile mới trong local mode dùng đường dẫn dưới local root, không `/var/lib/...`; validate ID/path traversal; không thay hành vi Linux ngoài local mode.
- [x] Thêm dry-run updater: danh sách copy/bỏ qua/xung đột, không ghi file. Bổ sung launcher và docs vào manifest.
- [x] Giữ config local mặc định; báo xung đột config thay vì âm thầm ghi đè. Chốt cơ chế lựa chọn từng file trước thêm UI; giữ chặn destination dirty hiện có.
- [x] Test source=destination, đường dẫn sai, dry-run không đổi bytes, data/session/secrets/env/runtime/provider/platform config được bảo toàn.

**Acceptance:** Có thể xem chính xác những gì sẽ thay đổi; profile mới chạy được theo layout Windows.

## Đợt B — Workflow incident

### Task 5: Timeline và giải thích quyết định

**Files:** `mbi/application/incident_ports.py`, `mbi/adapters/state/incident_management.py`, `mbi_api/routes/incidents.py`, `ui/frontend/src/api.ts`, `types.ts`, `pages/IncidentsPage.tsx`, `tests/application/test_incident_management.py`, `tests/api/test_mbi_api.py`.

**Contract:** Detail có DTO rõ thay `any`; timeline phân biệt event time, published time và observed/ingested time. Thời gian không có phải thể hiện “không rõ”, không suy ra từ timestamp khác.

- [x] Dùng observation/revision/audit đã lưu; hiển thị nguồn, rule, reason_codes, material delta và suppression reason.
- [x] Với dữ liệu cũ thiếu thông tin, trả null/unknown; không dựng lại lý do bằng policy hiện tại rồi trình bày như lý do lịch sử.
- [x] Hiển thị điểm matching như heuristic và căn cứ overlap, không phần trăm xác suất.
- [ ] Test new/update/duplicate/uncertain, nhiều rule, thiếu audit và timezone; build frontend và kiểm tra detail bằng fixture.

**Acceptance:** Người vận hành trả lời được “vì sao gộp/bỏ qua/cập nhật” từ màn hình detail.

### Task 6: Hàng đợi cần rà soát

**Files:** incident ports/store, `mbi_api/routes/incidents.py`, `pages/IncidentsPage.tsx`, tests resolver/enforcement/management/API; thêm use case trong `mbi/application/` khi thao tác ghi cần transaction chung.

**Contract:** Queue lấy uncertain, nhiều candidate, thiếu identity và fact chưa biết từ dữ liệu đã lưu. Bản đầu chỉ đọc, lọc và mở detail; bước sau mới cho xác nhận liên kết/tạo mới/bỏ qua.

- [x] Thêm endpoint phân trang queue theo profile, reason và trạng thái review; test observation không có incident vẫn xuất hiện.
- [x] Thiết kế thao tác ghi với candidate/version đã xem; version cũ trả 409 và yêu cầu tải lại.
- [x] Lưu quyết định thủ công append-only, kèm lý do/thời điểm; giữ nguyên machine decision và policy snapshot lịch sử.
- [x] Thao tác review chỉ sửa registry theo use case đã kiểm thử; không tự phát lại publisher/outbox. Nếu cần publish, lập hành động riêng có preview.
- [ ] Test cách ly profile, gửi lặp, rollback và stale candidate; UI có lọc lý do, lượng tồn và liên kết nguồn.

**Acceptance:** Không phải dò từng incident để tìm observation mơ hồ; mọi xác nhận đều truy vết được.

### Task 7: Đánh dấu cập nhật đã xem

**Files:** `sqlite_schema.py`, `sqlite_migration.py`, `sqlite_store.py`, incident ports/API/UI, tests migration/enforcement/API.

**Contract:** Thêm sequence thay đổi có ý nghĩa và local read-state theo profile/incident. Một người vận hành local, chưa thêm tài khoản/quyền. Create/material revision/manual correction tạo thay đổi; duplicate chỉ cập nhật last_seen không tạo unread.

- [x] So sánh mở rộng revision hiện có với event journal nhỏ; chọn phương án ít code nhất vẫn có sequence ổn định và transaction chung.
- [x] Mark-read nhận sequence đã hiển thị, không lấy “mới nhất” sau khi request tới server; cập nhật đến sau vẫn unread.
- [x] Migration giữ checkpoint/outbox nguyên trạng; bản đầu coi lịch sử trước migration đã đọc, trừ khi người dùng chọn nhập backlog riêng.
- [ ] Test race update/mark-read, duplicate, reopen, profile isolation và dữ liệu lịch sử; UI thêm bộ lọc chưa xem và số cập nhật.

**Acceptance:** Unread phản ánh thay đổi đáng đọc, không tăng vì mỗi lần cùng sự việc được nhắc lại.

### Task 8: Preview merge/split và audit thao tác

**Files:** `mbi/adapters/state/incident_management.py`, `sqlite_schema.py`, `sqlite_migration.py`, `mbi_api/routes/incidents.py`, `pages/IncidentsPage.tsx`, tests management/API.

- [x] Preview liệt kê incident/observation/fact/rule bị di chuyển và ảnh hưởng số lượng; commit xác minh version hoặc digest của preview.
- [ ] Yêu cầu lý do; ghi operation ID, thời điểm, identity local của phiên thao tác và snapshot tối thiểu các row bị tác động. Identity local dùng truy vết, không trình bày như authentication.
- [x] Giữ redirect từ ID đã merge sang canonical ID; đọc link cũ còn truy cập được. Không tự huỷ hay phát lại pending outbox.
- [ ] Test preview không ghi, commit stale trả 409, lỗi giữa transaction rollback, liên kết cũ và ảnh hưởng outbox.

**Acceptance:** Người dùng thấy phạm vi trước xác nhận; lưu đủ bằng chứng để triển khai undo ở task 12.

## Đợt C — Chất lượng phân loại

### Task 9: Baseline và bộ mẫu đánh giá

**Files:** tests incident resolver/enforcement/domain, fixture tổng hợp trong `tests/fixtures/`; báo cáo cục bộ dưới `reports/`, không commit nội dung nguồn nhạy cảm.

- [x] Đọc snapshot local bằng `mode=ro`; thống kê missing identity/facts/audit, uncertain, candidate count, duplicate và tuổi incident. Nếu không có dataset, ghi rõ và dùng fixture tổng hợp, không tuyên bố chất lượng thực tế.
- [ ] Gán nhãn mẫu: cùng CVE khác chiến dịch, cùng actor khác nạn nhân, nhiều rule, tin muộn, fact đính chính, duplicate và hết TTL.
- [ ] Đo false merge, false split, bỏ sót material update, thời gian review và latency; nêu số mẫu/mẫu số. Không dùng confidence hiện tại như xác suất đã hiệu chuẩn.
- [ ] Chạy baseline thuật toán hiện tại trước thay matching; ngưỡng chấp nhận chất lượng cần chốt trên mẫu đã gán nhãn, không tự đặt tỷ lệ đẹp.

**Acceptance:** Mọi thay đổi matching tiếp theo có before/after trên cùng bộ mẫu, không chỉ test implementation.

### Task 10: Cảnh báo policy có nguy cơ suppression

**Files:** cấu hình rule và validator được graph xác định, `mbi/application/incidents.py` nếu cần, rule editor hiện có, tests configuration/resolver/UI.

- [x] Cảnh báo material_fact_types rỗng khi bật dedup và identity quá rộng; phân biệt policy chủ ý với lỗi cấu hình.
- [x] Hiển thị ví dụ tác động trong editor và audit rule; trước mắt không đổi default matching của rule đang chạy.
- [x] Test policy cũ vẫn load, cảnh báo đúng vị trí và không báo sai cho mode không dedup; thêm mẫu vào task 9.

**Acceptance:** Người sửa rule thấy lý do một update có thể bị suppression trước khi lưu/áp dụng.

### Task 11: Identity có kiểu và fact có vòng đời

**Files:** `mbi/domain/incidents.py`, resolver, analyzer/parser qua graph, ports, `sqlite_schema.py`, `sqlite_migration.py`, `sqlite_store.py`, detail UI và tests domain/resolver/enforcement/migration.

**Contract đề xuất:** identity gồm type + normalized value; entity (CVE/actor/product) là bằng chứng liên quan, không mặc nhiên là incident. Fact giữ claim_status, evidence, provenance và quan hệ supersedes/retracts; không xoá chứng cứ cũ.

- [ ] Thiết kế trên bộ mẫu task 9; bắt đầu chuẩn hoá CVE và kiểu identity rõ, tránh tạo entity service riêng.
- [ ] Migration giữ nguyên identity/fact legacy, đánh dấu chưa chuẩn hoá; chỉ backfill trên bản sao và xuất diff để review. Không tự merge lịch sử.
- [x] Giữ chế độ compatibility; chạy shadow so sánh old/new, không tác động checkpoint/outbox. Tách rollout normalization và rollout matching để xác định nguồn sai lệch.
- [ ] Kiểm thử collision, casing, identity nhiều rule, thời gian/TTL, fact unknown, phủ định và đính chính; giao diện hiển thị fact hiện hành lẫn lịch sử nguồn.
- [ ] Chỉ bật matching mới khi bộ mẫu đạt tiêu chí và đã review chênh lệch; rollback bằng config về matcher cũ, giữ schema additive tương thích.

**Acceptance:** Cùng một entity không buộc mọi bài viết thành một incident; đính chính được ghi nhận mà không mất lịch sử.

## Đợt D — Khôi phục và hiệu năng

### Task 12: Backup/restore và undo có kiểm tra xung đột

**Files:** tái sử dụng `scripts/setup_local_snapshot.py`, state helpers/job runner, API operation/UI có sẵn, tests snapshot/management/API.

- [x] Làm backup bằng SQLite backup API cho DB đang dùng; manifest gồm schema, profile, checkpoint và hash file. Giới hạn MVP vào state/jobs; session/secret có backup riêng, không đưa vào download mặc định.
- [x] Kiểm tra integrity, foreign keys và restore thử vào thư mục tạm trước bàn giao. Với nhiều DB, ghi rõ snapshot theo từng DB; không tuyên bố toàn bộ là một transaction.
- [x] Restore thật yêu cầu dừng writer/job tương ứng và đóng connection, backup hiện trạng, validate destination dưới local root và replace an toàn. Không restore DB đang mở; hiển thị tác động pending outbox/receipt có thể làm phát lại tin.
- [x] Undo merge/split dùng snapshot task 8, chỉ khi các row bị tác động chưa có mutation mới. Nếu xung đột, từ chối và hướng dẫn review thủ công; không restore toàn DB để undo một thao tác.
- [ ] Test backup khi WAL có dữ liệu, hash sai, restore lỗi, writer còn chạy, undo sau update mới và undo lặp.

**Acceptance:** Có thể khôi phục trên bản sao và chứng minh checkpoint/outbox đúng trước khi thao tác dữ liệu thật.

### Task 13: Tối ưu truy vấn theo số đo

**Files:** `mbi_api/routes/incidents.py`, audit reader/store, `semantic_store.py` nếu bottleneck ở fallback, tests list/API và benchmark fixture.

- [x] Đo list/search/queue và semantic fallback trên tập đại diện; lưu số row và thời gian, dùng EXPLAIN QUERY PLAN.
- [x] Ưu tiên chuyển filter/sort/pagination hiện làm trên toàn bộ cards sang SQLite, keyset ổn định có tie-breaker; chỉ thêm index cho truy vấn đo được.
- [x] Giữ contract search/sort/date/timezone và cursor invalid; test không thiếu/lặp row khi timestamp trùng.
- [x] Chưa thêm vector DB. Chỉ tối ưu vector fallback khi đo cho thấy đây là bottleneck và vẫn giữ chất lượng candidate trên bộ mẫu.

**Acceptance:** Truy vấn không phải tải toàn bộ registry để trả một trang; chất lượng matching không đổi ngoài rollout đã phê duyệt.

## Kiểm chứng mỗi phần bàn giao

- [x] Chạy test đúng phạm vi: `.venv\Scripts\python.exe -m pytest <test-files>`; thay `test-files` bằng nhóm trong task, thêm regression nối caller khi cần.
- [ ] Backend: lint các file đã đổi theo cấu hình repo. Frontend: `npm --prefix ui/frontend run build`; kiểm tra UI bằng fixture, keyboard và lỗi API. Không thêm test framework frontend chỉ cho đổi nhãn/trạng thái đơn giản.
- [ ] Migration: test DB version cũ, dữ liệu rỗng, dữ liệu legacy, rollback transaction và nâng cấp lại; đối chiếu checkpoint/outbox/receipt trước–sau.
- [ ] Cập nhật tài liệu chuẩn phản ánh phần đã triển khai; chạy `.venv\Scripts\python.exe -m pytest tests/docs`.
- [ ] Nếu commit: graph detect-changes đầy đủ và review diff riêng, không đưa thay đổi có sẵn của người dùng vào commit.

## Phạm vi chưa làm

Không chuyển PostgreSQL, microservice, cloud deployment, đa người dùng/auth, vector service, hoặc tự động tái phân loại toàn bộ lịch sử. Các phần này chưa giải quyết điểm nghẽn đã xác nhận của máy dev Windows.

**Ghi chú kế hoạch ban đầu:** thực hiện task 1–2 thành đợt đầu nhỏ; kiểm thử trên state fixture rồi thử launcher trên máy Windows. Chưa chạy ingestion, migration hay thao tác ghi dữ liệu thật chỉ để xác minh kế hoạch.

## Trạng thái triển khai 2026-10-10

Nhật ký bằng chứng: [windows-incident-progress](2026-10-09-windows-incident-progress.md). Các checkbox chưa đánh dấu giữ đúng những bước chưa kiểm chứng trọn vẹn; không ngầm mở gate matching. Phần code task 1–8, 10, 12 và tối ưu trang task 13 đã được triển khai. Task 9/11 có baseline, mẫu synthetic và shadow; còn gán nhãn dữ liệu thật, chốt ngưỡng chất lượng, so sánh old/new và rollout. Database thật chưa migration; search nội dung giữ fallback cũ.
