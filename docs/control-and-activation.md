# Cơ chế kiểm soát và kích hoạt

Tài liệu này trả lời bốn câu hỏi vận hành cốt lõi:

1. Ai hoặc thành phần nào quyết định hệ thống chạy theo cách nào?
2. Điều gì kích hoạt một execution flow?
3. Một thay đổi config/code có hiệu lực từ lúc nào?
4. Cơ chế nào ngăn chạy trùng, mất tin hoặc deploy nửa vời?

## 1. Trạng thái production chuẩn

Tại phiên bản hiện tại:

```toml
[service]
mode = "triggered"
timezone = "Asia/Ho_Chi_Minh"
active_days = ["monday", "tuesday", "wednesday", "thursday", "friday"]

[service.trigger]
schedule_type = "structured"
every_minutes = 60
active_start = "07:00"
active_end = "18:00"
```

Compiler tạo 12 mốc mỗi ngày hoạt động, cách nhau 60 phút: 07:00, 08:00, 09:00, 10:00, 11:00, 12:00, 13:00, 14:00, 15:00, 16:00, 17:00 và 18:00 theo `Asia/Ho_Chi_Minh`.

Deployment plan active gồm:

| Unit | Trạng thái mong đợi | Vai trò |
| --- | --- | --- |
| `mti-digest.timer` | enabled, active (waiting) | kích hoạt theo lịch |
| `mti-digest.service` | static, inactive giữa các run | chạy một batch rồi thoát |

Không có listener realtime active. Các unit realtime thuộc managed set để deploy có thể loại bỏ chúng khi đổi mode; sự hiện diện của source code hoặc file tham chiếu realtime không có nghĩa production đang monitor realtime.

## 2. Sáu mặt phẳng kiểm soát

```text
Git/config control ───────► composition control
       │                         │
       ▼                         ▼
deployment control ──────► activation control
       │                         │
       ▼                         ▼
state/audit control ◄──── execution + delivery control
```

### 2.1 Git và config control

- branch `master` trên production remote là nguồn code được deploy;
- `config/production.toml` xác định bundle và thứ tự include mặc định;
- `config/channel_profiles.json` và `config/profiles/<id>/` cho phép quản lý cấu hình và chu kỳ riêng cho từng kênh giám sát (MTI, SNI, v.v.);
- mỗi responsibility chỉ có một file owner;
- secret không nằm trong Git mà nằm trong `/etc/mti-digest/mti-digest.env`;
- `bundle_hash` liên kết run với nội dung cấu hình/rule.

Git commit chỉ mô tả desired state. Nó chưa phải bằng chứng runtime đã thay đổi.

### 2.2 Composition control

`components.toml` chọn các key `source`, `analyzer`, `renderer`, `publisher`, `state_store`, `report_store`. `ApplicationFactory` resolve key qua `ComponentRegistry`. Unknown key hoặc duplicate registration làm build thất bại trước side effect.

Không có dynamic import từ string tuỳ ý. Chỉ implementation được code đăng ký mới có thể được config chọn.

### 2.3 Deployment control

`SystemdCompiler` đọc typed config và sinh `DeploymentPlan` gồm:

- unit content mong muốn;
- toàn bộ managed unit;
- unit cần enable;
- unit cần start.

`deploy.sh` kiểm tra tên/unit manifest, verify systemd, backup state, snapshot deployment, thay runtime và rollback nếu activation lỗi. Script không fetch code; post-receive hook checkout commit trước rồi mới gọi `sync` và `check` bằng sudoers có giới hạn.

### 2.4 Activation control

Trong mode triggered, systemd timer là authority về thời gian. Python không có scheduler loop. Mỗi activation tạo process mới nên process luôn load bundle đã deploy tại thời điểm bắt đầu.

Manual activation có ba mức:

- `--dry-run`: đọc/analyze/render nhưng không gửi và không commit;
- `probe-delivery`: chỉ kiểm tra publisher, không đọc source và không commit;
- run thật: đọc source, có thể gửi và commit.

### 2.5 Execution và delivery control

`run.lock` ngăn timer và manual run xử lý cùng lúc. `RunDigest` kiểm soát thứ tự fetch → analyze → render → deliver → checkpoint. Schema/accounting validation chặn output LLM không đủ ID. Publisher chỉ trả receipt sau summary và document.

### 2.6 State và audit control

- `state.json`: checkpoint durable;
- `manifests/*.json`: trạng thái nghiệp vụ từng run;
- `reports/*.md`: artifact người đọc;
- `reports/.runs/<run_id>/`: input/rule/schema/result và stage artifact hạn chế quyền;
- journal: log process/systemd;
- backup: snapshot trước deploy.

Không dùng riêng một nguồn để kết luận thành công. Bằng chứng tối thiểu là service exit 0, manifest terminal hợp lệ và Telegram receipt khi có delivery.

## 3. Vòng đời config

```text
edit include TOML
  → local load/validate
  → compile deployment plan
  → test/review
  → commit + push master
  → production checkout
  → stage runtime
  → validate credential/readiness
  → compile + systemd-analyze verify
  → backup + transactional switch
  → timer kích hoạt process kế tiếp
  → process load config mới
```

### Thời điểm có hiệu lực

- Thay đổi config trong local: chưa có hiệu lực production.
- Commit nhưng chưa push/deploy: chưa có hiệu lực production.
- Deploy thành công: runtime và unit mới đã active.
- Với mode triggered: business behavior mới được dùng từ **batch bắt đầu tiếp theo**.
- Một process đã load config không hot-reload giữa run.

Để đáp ứng yêu cầu “chỉ có hiệu lực từ batch tiếp theo”, deploy giữa hai mốc timer, khi `mti-digest.service` đang inactive. `deploy.sh sync` quản lý và có thể stop unit active; không deploy giữa một batch dài nếu không chấp nhận huỷ batch đó.

## 4. Cơ chế kích hoạt tự động

### Structured schedule

`SystemdCompiler._calendars()` đi từ `active_start` tới `active_end` theo `every_minutes`, **bao gồm cả end**. `active_days` được map thành calendar weekday, timezone được gắn trực tiếp vào `OnCalendar`.

Ví dụ production:

```text
Mon..Fri *-*-* 07:00:00 Asia/Ho_Chi_Minh
...
Mon..Fri *-*-* 18:00:00 Asia/Ho_Chi_Minh
```

Timer dùng:

- `Persistent=true`: systemd có thể catch up lần bị lỡ theo semantic timer;
- `AccuracySec=1s`;
- `RandomizedDelaySec=0`;
- unit target rõ ràng.

### Raw calendar

`schedule_type = "raw_calendar"` cho phép một biểu thức systemd calendar duy nhất qua `raw_calendar`. Chỉ dùng khi structured schedule không biểu diễn được yêu cầu; raw calendar khó review và dễ phụ thuộc syntax systemd hơn.

### Mode realtime được hỗ trợ nhưng inactive

Khi `service.mode = "realtime"`, compiler tạo plan khác: overnight batch, listener start, listener stop và ba timer. Mode này dùng cùng `RunDigest` cho catch-up/batch và `DispatchPolicy` cho message live. Chuyển mode là thay đổi deployment topology, không chỉ thay một interval; phải compile/check unit trước deploy.

## 5. Ma trận command và side effect

| Command | Đọc source | Gọi Codex | Ghi report/artifact | Gửi Telegram | Đổi checkpoint |
| --- | --- | --- | --- | --- | --- |
| `validate` | Không | readiness probe ngắn | Có thể dùng temp/schema | Không | Không |
| `status` | Không | Không | Không | Không | Không |
| `compile-deployment` | Không | Không | ghi output directory | Không | Không |
| `bootstrap` | đọc latest ID | Không | Không | Không | **Có**, khởi tạo checkpoint |
| `run --dry-run` | Có | Có | Có | Không | Không |
| `probe-delivery` | Không | Không | Có report probe | **Có** | Không |
| `run` | Có | Có | Có | **Có nếu có tin** | **Có sau delivery** |
| `realtime` | Có + listen | Có | Có | Có | Có sau từng delivery |
| maintenance sample | recent only | Có | Có | Không | Không |
| rebase | recent metadata | Không | audit tuỳ script | Không | **Có, có thể lùi** |

Mọi command có side effect phải chạy bằng service user và environment production đúng; không copy secret ra shell history.

## 6. CLI control

Operational API chính:

```text
python -m mti_digest validate --config <path>
python -m mti_digest bootstrap --config <path>
python -m mti_digest run [--dry-run] --config <path>
python -m mti_digest probe-delivery --config <path>
python -m mti_digest realtime --config <path>
python -m mti_digest compile-deployment --config <path> --output <empty-dir>
python -m mti_digest status [--config <path>]
```

CLI là adapter mỏng:

- parse argument;
- load application/config;
- gọi một operation có nghĩa;
- map exception sang exit code an toàn;
- không chứa business transaction hoặc provider construction.

## 7. Lock và concurrency

### Run lock

`/var/lib/mti-digest/run.lock` được giữ từ trước khi load checkpoint tới khi run terminal. Lock dùng timeout 0: nếu đã có run, invocation thứ hai fail exit 75 thay vì đợi và bất ngờ chạy muộn.

### Checkpoint lock

`.checkpoint.lock` bảo vệ update state. Nó tách khỏi run lock vì maintenance operation cũng có thể update checkpoint và cần semantic rõ.

### Realtime operation lock

`asyncio.Lock` serialize accept/flush/catch-up trong một process listener. Nó không thay thế filesystem run lock giữa process.

## 8. Checkpoint như cơ chế kiểm soát tiến độ

Checkpoint `N` có nghĩa mọi message tới `N` đã được batch trước coi là hoàn tất theo delivery policy. Batch thường gọi `fetch_after(N)`.

Các transition hợp lệ:

```text
không có state ──bootstrap(latest)──► N
N ──successful delivery──► M, M >= N
N ──explicit rebase──► K, K có thể < N
```

Bootstrap bỏ toàn bộ backlog trước latest ID; vì vậy chỉ dùng lúc khởi tạo có chủ đích. Rebase có thể gây replay và gửi trùng; vì vậy chỉ dùng qua script/operation được kiểm soát.

## 9. Manifest như cơ chế kiểm soát trạng thái

Manifest ghi lại:

- `run_id`, thời gian bắt đầu/kết thúc;
- `rules_hash`;
- min/max/count message;
- chunk count và artifact;
- delivery state/Telegram message IDs;
- error category/detail đã khử nhạy cảm.

Quyết định operator theo terminal status:

| Status | Ý nghĩa | Hành động chuẩn |
| --- | --- | --- |
| `no_new_messages` | checkpoint không có message mới | không xử lý |
| `dry_run` | report tạo nhưng không gửi/commit | xem artifact, state giữ nguyên |
| `committed` | delivery và checkpoint hoàn tất | thành công |
| `delivered_uncommitted` | đã gửi, state chưa tiến | điều tra receipt/state trước retry |
| `failed` | lỗi trước durable delivery | sửa nguyên nhân rồi retry |
| `started/analyzed/rendered/delivered` còn treo | process có thể bị dừng giữa bước | đối chiếu journal và receipt |

## 10. LLM contract control

Codex không được quyền quyết định message set. Application đưa expected IDs vào schema động và kiểm tra lại sau output. Control stack:

```text
trusted rules + exact expected IDs
  → prompt coi message là untrusted evidence
  → output schema per ID
  → adapter normalization
  → schema validation
  → exact-set accounting validation
  → known-rule/evidence/count validation
```

Nếu thiếu ID, batch fail; không tự lấp finding, bỏ message hoặc nới validator. Sửa contract phải đồng bộ prompt, base schema, dynamic schema builder, normalizer, stage validator và contract tests.

## 11. Deployment activation và rollback

Deployment chỉ được activate sau khi staging pass. Managed unit set gồm cả triggered và realtime để switching loại bỏ unit của mode cũ.

Nếu lỗi sau khi deactivation bắt đầu, rollback:

- stop/disable unit mới;
- khôi phục runtime trước;
- khôi phục unit file snapshot;
- daemon-reload;
- enable/start lại unit từng active trước đó.

State backup được tạo trước khi stop/activate. Backup không thay thế transaction rollback, nhưng là đường phục hồi nếu filesystem/runtime gặp lỗi ngoài transaction.

## 12. Thay đổi phổ biến và control bắt buộc

| Thay đổi | Control tối thiểu trước deploy | Có hiệu lực |
| --- | --- | --- |
| bật/tắt rule | config validate, rule/accounting test, dry-run mẫu | batch kế tiếp |
| đổi model Codex | validate readiness, contract sample | batch kế tiếp |
| đổi interval/khung giờ | config + compile plan + xem calendar | timer plan sau deploy |
| đổi destination | validate secret/destination + probe | delivery kế tiếp |
| đổi component key | registry resolution + contract test | process kế tiếp |
| đổi schema LLM | schema/normalizer/accounting tests | batch kế tiếp |
| đổi mode | runtime + compiler + deployment tests, kiểm tra unit managed | topology sau deploy |
| state migration | backup, migration validator, rollback rehearsal | khi migration commit thành công |

## 14. Incident mode shadow/enforce và rollback

`config/incidents.toml` sở hữu `incidents.mode` với hai giá trị `shadow` và `enforce`.
Mặc định production là `incidents.mode = "shadow"`: resolver vẫn chạy, decision vẫn persist
trong SQLite và CLI read-only, nhưng report projection giữ byte-equivalent với pipeline cũ.

Chuyển sang `incidents.mode = "enforce"` là thay đổi projection mode, có hiệu lực từ batch
triggered kế tiếp sau deploy thành công (cùng lifecycle mục 3, không hot-reload giữa run).
Enforce chỉ được deploy bằng một release config-only riêng sau shadow evidence và sign-off
ghi trong runbook mục 22: zero known false suppression decisions, reason codes giải thích
được, TTL đúng 90/180/30 ngày, không lỗi migration/outbox.

Rollback projection sai bằng cách trả config về `incidents.mode = "shadow"` rồi deploy lại
theo mục 4 và xác nhận `deploy.sh check`. Rollback này không chạm operational store;
do not roll operational state back to JSON. SQLite vẫn là store duy nhất sau Task 3.

## 13. Bằng chứng xác nhận

### Config/deploy thành công

- deploy output kết thúc thành công;
- `deploy.sh check` load config/status và compile plan được;
- đúng unit được enable/active;
- timer next trigger khớp schedule.

### Probe thành công

- command exit 0;
- người nhận thấy cả summary và attachment;
- checkpoint không thay đổi.

### Batch thành công

- service exit 0;
- manifest terminal là `committed` hoặc `no_new_messages`;
- nếu có message, report tồn tại và Telegram receipt có trong manifest;
- checkpoint bằng ID cuối batch đã delivery.

“Service đã start” hoặc “có file report” riêng lẻ không đủ chứng minh delivery hoàn chỉnh.
