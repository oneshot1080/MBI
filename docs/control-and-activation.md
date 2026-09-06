# Cơ chế kiểm soát và kích hoạt

Tài liệu này trả lời bốn câu hỏi vận hành cốt lõi của nền tảng MBI:

1. Ai hoặc thành phần nào quyết định hệ thống chạy theo cách nào?
2. Điều gì kích hoạt một execution flow của từng profile?
3. Một thay đổi config/code có hiệu lực từ lúc nào?
4. Cơ chế nào ngăn chạy trùng, mất tin hoặc deploy nửa vời?

## 1. Trạng thái production chuẩn

Tại phiên bản production hiện tại, cả hai profile **MTI** và **SNI** đều vận hành ở chế độ `mode = "triggered"`:

### Profile MTI — MB Threat Intelligence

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

[incidents]
mode = "enforce"
```

Compiler tạo 12 mốc OnCalendar mỗi ngày hoạt động, cách nhau 60 phút: 07:00, 08:00, 09:00, 10:00, 11:00, 12:00, 13:00, 14:00, 15:00, 16:00, 17:00 và 18:00 theo `Asia/Ho_Chi_Minh`.

### Profile SNI — Service Intelligence

```toml
[service]
mode = "triggered"
timezone = "Asia/Ho_Chi_Minh"
active_days = ["monday", "tuesday", "wednesday", "thursday", "friday"]

[service.trigger]
schedule_type = "structured"
every_minutes = 10
active_start = "08:00"
active_end = "19:00"

[incidents]
mode = "enforce"
```

Compiler tạo 67 mốc OnCalendar mỗi ngày hoạt động, cách nhau 10 phút: từ 08:00 đến 19:00 theo `Asia/Ho_Chi_Minh`.

Deployment plan active gồm:

| Unit | Trạng thái mong đợi | Vai trò |
| --- | --- | --- |
| `mbi-mti.timer` | enabled, active (waiting) | kích hoạt MTI theo lịch 60 phút |
| `mbi-mti.service` | static, inactive giữa các run | chạy một batch MTI rồi thoát |
| `mbi-sni.timer` | enabled, active (waiting) | kích hoạt SNI theo lịch 10 phút |
| `mbi-sni.service` | static, inactive giữa các run | chạy một batch SNI rồi thoát |
| `mbi-admin.service` | enabled, active (running) | Admin Console phục vụ API và UI |

Không có listener realtime active. Các unit realtime thuộc managed set để deploy có thể loại bỏ chúng khi đổi mode; sự hiện diện của source code hoặc capability realtime không có nghĩa production đang monitor realtime.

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
- `config/platform.toml` khai báo đường dẫn shared runtime và control plane;
- `config/profiles/<id>/` chứa các bundle tự chứa cho từng profile (MTI, SNI);
- mỗi responsibility chỉ có một file owner trong bundle;
- secret không nằm trong Git mà nằm trong `/etc/mbi/mbi.env`;
- `bundle_hash` liên kết run với nội dung cấu hình/rule.

Git commit chỉ mô tả desired state. Nó chưa phải bằng chứng runtime đã thay đổi.

### 2.2 Composition control

`components.toml` của mỗi profile chọn các key `source`, `analyzer`, `renderer`, `publisher`, `state_store`, `report_store`. `ApplicationFactory` resolve key qua `ComponentRegistry`. Unknown key hoặc duplicate registration làm build thất bại trước side effect.

Không có dynamic import từ string tuỳ ý. Chỉ implementation được code đăng ký mới có thể được config chọn.

### 2.3 Deployment control

`deploy.sh` là entrypoint deploy có kiểm soát:
- `deploy.sh sync`: kiểm tra credential, compile và cài đặt runtime chung;
- `deploy.sh activate-profile <id>`: biên dịch và cài đặt riêng rẽ các unit cho profile chỉ định;
- `deploy.sh migrate-layout`: di trú an toàn dữ liệu từ legacy path sang cấu trúc profile mới;
- `deploy.sh rollback-last-layout`: phục hồi nguyên trạng layout backup an toàn.

### 2.4 Activation control

Systemd timers (`mbi-mti.timer`, `mbi-sni.timer`) chịu trách nhiệm kích hoạt các service oneshot. Không có tiến trình daemon chạy ngầm chiếm dụng CPU liên tục cho việc kích hoạt digest.

### 2.5 Execution & Delivery control

- Mỗi profile sở hữu lock riêng (`/var/lib/mti/locks/run.lock`, `/var/lib/sni/locks/run.lock`);
- Giao hàng Telegram thông qua `delivery_outbox` bền vững trong SQLite;
- Checkpoint chỉ commit khi delivery đã thành công.

### 2.6 State & Audit control

Toàn bộ checkpoint, run records, observations và incidents được lưu trữ bền vững trong file SQLite riêng biệt của từng profile (`/var/lib/mti/mti-state.sqlite`, `/var/lib/sni/sni-state.sqlite`). Config MTI vẫn dùng đường dẫn logic `/var/lib/mti-state.sqlite`, được deploy tạo symlink tới file vật lý trên.

## 3. Vòng đời config

Một thay đổi cấu hình trải qua các bước:

```text
Chỉnh sửa cấu hình (qua Git hoặc Admin Console)
  → Kiểm tra tính hợp lệ bằng schema và logic validation
  → Lưu trữ và commit vào Git repository
  → Triển khai vào runtime qua deploy.sh hoặc Admin API
  → Áp dụng: có hiệu lực từ batch kích hoạt kế tiếp
```

Cấu hình không bao giờ được hot-reload giữa một batch đang chạy dở để tránh tính bất định của dữ liệu.

## 4. Cơ chế kích hoạt tự động

Các unit timer quản lý lịch OnCalendar chính xác:

- `mbi-mti.timer` kích hoạt `mbi-mti.service` vào các mốc chẵn giờ từ 07:00 đến 18:00 (Thứ 2 - Thứ 6).
- `mbi-sni.timer` kích hoạt `mbi-sni.service` vào các mốc 10 phút từ 08:00 đến 19:00 (Thứ 2 - Thứ 6).

Khi timer kích hoạt:
1. Systemd tạo tiến trình thực thi lệnh `python -m mbi run --profile <id>`.
2. Ứng dụng nạp `ProfileConfig` từ thư mục bundle của profile.
3. Khởi tạo `run.lock` để ngăn chặn chạy trùng lặp.
4. Nạp checkpoint hiện tại và thực thi pipeline.

## 5. Ma trận command và side effect

| Lệnh thực thi | Đọc nguồn | Ghi Report | Gửi Telegram | Ghi SQLite Outbox | Cập nhật Checkpoint |
| --- | --- | --- | --- | --- | --- |
| `mbi validate --profile <id>` | Không | Không | Không | Không | Không |
| `mbi status --profile <id>` | Không | Không | Không | Không | Không |
| `mbi probe-delivery --profile <id>` | Không | Không | Có (probe test) | Không | Không |
| `mbi run --dry-run --profile <id>` | Có | Có | Không | Không | Không |
| `mbi run --profile <id>` | Có | Có | Có | Có | Có |
| `rebase_recent.py` | Có | Không | Không | Không | Có (có thể lùi) |

Mọi thao tác có side effect đều yêu cầu user `mbi` và chỉ định profile tường minh qua `--profile <id>`.

## 6. CLI control

Operational API chính của hệ thống MBI:

```text
python -m mbi validate --profile <id>
python -m mbi bootstrap --profile <id>
python -m mbi run [--dry-run] --profile <id>
python -m mbi probe-delivery --profile <id>
python -m mbi realtime --profile <id>
python -m mbi compile-deployment --profile <id> --output <dir>
python -m mbi status --profile <id>
python -m mbi profiles
```

CLI đóng vai trò là adapter mỏng, kiểm tra tham số, yêu cầu `--profile` bắt buộc đối với mọi lệnh nghiệp vụ và chuyển giao thực thi cho Application core.

## 7. Lock và concurrency

### Run lock

Mỗi profile sở hữu một file lock riêng:
- MTI: `/var/lib/mti/locks/run.lock`
- SNI: `/var/lib/sni/locks/run.lock`

Lock được giữ từ thời điểm bắt đầu batch đến khi hoàn tất. Sử dụng cờ non-blocking: nếu một tiến trình khác đang giữ lock, tiến trình mới sẽ lập tức thoát với mã lỗi 75 (`EX_TEMPFAIL`) để tránh chạy chồng chéo ngoài ý muốn.

### Checkpoint lock

Bảo vệ giao dịch ghi vào bảng `checkpoint` và `delivery_outbox` trong SQLite, tách biệt với lock của file system để bảo đảm tính nhất quán ACID.

## 8. Checkpoint như cơ chế kiểm soát tiến độ

Checkpoint `N` đại diện cho ID message lớn nhất đã được xử lý và gửi thành công tới đích. Tiến trình kế tiếp luôn bắt đầu từ `fetch_after(N)`. Checkpoint chỉ tiến đơn điệu khi delivery thành công.

## 9. Manifest như cơ chế kiểm soát trạng thái

Trạng thái từng run được lưu trữ trong bảng `runs` và phản ánh qua manifest:

| Trạng thái | Ý nghĩa | Hành động chuẩn |
| --- | --- | --- |
| `no_new_messages` | Không có tin tức mới sau checkpoint | Không cần hành động |
| `dry_run` | Báo cáo đã render nhưng không gửi Telegram | Xem artifact, checkpoint giữ nguyên |
| `committed` | Đã gửi báo cáo và commit checkpoint thành công | Hoàn tất |
| `delivered_uncommitted` | Báo cáo đã gửi tới Telegram nhưng commit DB bị gián đoạn | Điều tra receipt trước khi chạy lại |
| `failed` | Lỗi xảy ra trước khi gửi báo cáo | Sửa nguyên nhân lỗi rồi retry |

## 10. LLM contract control

Codex LLM không được tự ý quyết định danh sách message. Application đưa danh sách message ID chính xác vào JSON schema động và đối chiếu output với 100% accounting validation. Nếu thiếu bất kỳ message ID nào, batch lập tức bị fail để bảo đảm không bỏ sót tin tức.

## 11. Deployment activation và rollback

Deployment chỉ được kích hoạt sau khi đã kiểm tra cú pháp và cấu hình. Quy trình rollback:
1. Dừng các service mới (`mbi-<profile>.service`).
2. Khôi phục runtime trước đó (`runtime.previous`).
3. Reload systemd daemon và kích hoạt lại các timer trước.

## 12. Thay đổi phổ biến và control bắt buộc

| Loại thay đổi | Biện pháp kiểm soát tối thiểu | Thời điểm có hiệu lực |
| --- | --- | --- |
| Bật/tắt rule | `mbi validate --profile <id>`, test accounting | Batch kế tiếp |
| Đổi model LLM | Kiểm tra contract sample, token limit | Batch kế tiếp |
| Đổi lịch/chu kỳ | Biên dịch deployment plan, kiểm tra timer | Sau khi kích hoạt lại timer |
| Đổi kênh nhận tin | Kiểm tra secret, chạy `probe-delivery` | Delivery kế tiếp |
| Di trú layout | Chạy `deploy.sh migrate-layout` có backup | Sau khi di trú hoàn tất |

## 14. Incident mode shadow/enforce và rollback

Cả hai profile MTI và SNI hiện đều vận hành ở chế độ `incidents.mode = "enforce"`:
- Resolver của Incident Registry thực thi đối chiếu mọi observation với lịch sử incident trong SQLite;
- Đưa ra quyết định loại trùng (`new_incident`, `material_update`, `duplicate_observation`);
- Chỉ các thông tin mới hoặc cập nhật trọng yếu mới xuất hiện trong báo cáo gửi tới Telegram;
- Dữ liệu lịch sử shadow được bảo toàn nguyên vẹn làm baseline cho chế độ enforce.

Trong trường hợp cần thiết, có thể chuyển tạm thời về `mode = "shadow"` bằng cách sửa file `incidents.toml` của profile tương ứng và deploy lại.

## 13. Bằng chứng xác nhận

### Config/deploy thành công

- Lệnh deploy kết thúc với exit code 0;
- `deploy.sh check` nạp được toàn bộ config của các profile;
- Đúng các unit `mbi-mti.timer`, `mbi-sni.timer`, `mbi-admin.service` ở trạng thái active;
- Thời gian kích hoạt kế tiếp của timer khớp chính xác với lịch trình khai báo.

### Probe thành công

- Lệnh `mbi probe-delivery --profile <id>` thoát với mã 0;
- Kênh Telegram đích nhận được cả tin nhắn summary và file Markdown đính kèm;
- Checkpoint trong SQLite không bị thay đổi.

### Batch thành công

- Service `mbi-<profile>.service` hoàn tất với exit code 0;
- Manifest cuối cùng ghi nhận trạng thái `committed` (hoặc `no_new_messages`);
- Báo cáo Markdown được lưu đúng thư mục;
- Checkpoint được cập nhật tới message ID mới nhất.

## 15. Quản lý profile qua Admin Console

Mở tab **Quản lý Profiles** để thực hiện lifecycle của bất kỳ profile nào.

### Thêm hoặc sửa

1. Chọn **Thêm profile** hoặc nút sửa ở profile cần thay đổi.
2. Nhập `id`, tên, domain và mô tả. `id` chỉ nhập khi tạo và không đổi được
   sau đó.
3. Profile mới mặc định disabled. Chỉ bật khi bundle đã sẵn sàng.
4. Lưu. API stage và validate toàn bộ bundle, sau đó tạo Git commit và audit.
5. Bấm **Áp dụng deployment** để chạy operation `sync` sau khi đã kiểm tra
   thay đổi.

### Xoá

1. UI đọc trước `GET /api/profiles/<id>/delete-preflight` và hiển thị unit đang
   active, unit enabled, nơi backup và runtime path được giữ lại.
2. Bấm nút xoá và xác nhận rõ ràng sau khi đọc preflight.
3. Hệ thống dừng/vô hiệu hóa các unit thuộc profile, backup bundle và xoá
   profile khỏi registry.
4. Operational database, checkpoint, reports, logs, work và locks vẫn được
   giữ lại dưới `/var/lib/<profile>/` hoặc path khai báo trong `runtime.toml`.
5. Nếu dừng hoặc vô hiệu hóa unit thất bại, thao tác dừng trước khi xoá bundle.

### Profile Workspace

Tab **Quản lý Profiles** là workspace trung tâm cho profile đang chọn. Nó cung
cấp context read-only (mode, timezone, source/destination, analyzer, rules,
runtime/database) và shortcut sang bốn capability đã tách riêng:

- **Config & prompt**: sửa từng file trong bundle; transaction validate toàn bộ
  profile trước khi commit.
- **Rules & catalogs**: thêm/sửa/xoá/bật tắt rule, sửa catalog dạng danh sách
  và sửa raw TOML; mọi thay đổi trả về trạng thái `pending` cho deployment.
- **Incidents**: đọc dữ liệu Incident Registry đúng database của profile.
- **Operations**: kích hoạt operation theo registry và xem job/log persistent
  đúng profile, không trộn với job của profile khác.

Khi chuyển profile, frontend tải lại incidents, rules, telemetry và jobs theo
`profile_id`. Không dùng endpoint không có profile scope cho các thao tác này.

Muốn phục hồi cấu hình, quản trị viên dùng bundle trong `.profile-backups/`
qua SSH, validate lại rồi chạy deployment. Secret không bao giờ được tạo,
đọc hoặc sửa trong Admin Console.
