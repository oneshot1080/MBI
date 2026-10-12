# Thiết kế Profile Workspace tương đương UI Streamlit cũ

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

Ngày: 2026-09-07  
Trạng thái: Đã được duyệt để lập kế hoạch triển khai  
Phạm vi: Khôi phục đầy đủ năng lực quản trị profile của Streamlit cũ trên Admin Console React/API hiện tại

## 1. Mục tiêu

Admin Console mới phải cung cấp đầy đủ năng lực mà UI Streamlit cũ từng có,
nhưng thực hiện theo kiến trúc profile-first, transaction-based và
provider-neutral hiện tại.

Profile là đơn vị quản trị độc lập gồm metadata, source, destination, mode,
lịch chạy, analyzer, prompt, ruleset, catalog, checkpoint, incident và runtime
status. Quản trị viên phải có thể hiểu và vận hành một profile từ một workspace
tập trung mà không phải sửa file thủ công.

Mục tiêu không phải phục hồi nguyên trạng Streamlit. Mục tiêu là đạt parity về
năng lực, đồng thời loại bỏ các hạn chế của UI cũ:

- Không quản lý profile bằng JSON phụ hoặc state trong browser.
- Không hard-code MTI/SNI trong luồng CRUD.
- Không ghi prompt/config trực tiếp bỏ qua transaction.
- Không trộn config state, runtime state và deployment state.
- Không để thao tác checkpoint hoặc rules tác động nhầm profile.
- Không hiển thị hoặc lưu secret trong UI/API/Git audit.

## 2. Kết quả rà soát UI Streamlit cũ

Nguồn tham chiếu chính là commit `5c4961f`, gồm:

- `ui/app_pages/profiles.py`
- `ui/app_pages/config_bundle.py`
- `ui/app_pages/rules.py`
- `ui/app_pages/prompts.py`
- `ui/app_pages/operations.py`

### 2.1. Năng lực profile page

Profile page cũ có các nhóm chức năng sau:

1. Chọn profile theo tên/domain.
2. Đăng ký profile mới với ID, tên, domain, mô tả.
3. Khai báo source adapter, source channel và destination.
4. Chọn analyzer vendor/model.
5. Chọn prompt template và ruleset template.
6. Khai báo active hours và interval.
7. Hiển thị tổng quan source, checkpoint, analyzer và rules metrics.
8. Xem source channel đã resolve từ environment.
9. Xem/reset checkpoint.
10. Xem/chỉnh Extract prompt và Synthesize prompt.
11. Xem/lọc/thêm rule theo profile.
12. Chỉnh metadata, status, schedule, source và destination.
13. Xem incident gần nhất theo profile.

Profile page cũ không cung cấp xoá profile hoàn chỉnh. Hàm xoá tồn tại trong
`profiles_manager`, nhưng UI không dùng nó để thực hiện lifecycle safe-delete.

### 2.2. Năng lực ở các trang liên quan

Trang Config Bundle cũ có:

- Chọn member/config file.
- Xem và chỉnh nội dung TOML.
- Validate proposed change.
- Xác nhận save.
- Activation sau khi save.

Trang Security Rules cũ có:

- Tìm kiếm và lọc rule.
- Thêm rule.
- Sửa rule.
- Bật/tắt rule.
- Xoá rule.
- CVSS, impact terms, security terms.
- Liên kết product/vendor catalog.

Trang Vendors & Prompts cũ có:

- Danh sách analyzer backend.
- Hướng dẫn chuyển vendor/model.
- Chỉnh system prompt.
- Mô tả source plugin.

## 3. Quyết định kiến trúc

### 3.1. Phương án được chọn

Chọn Profile Workspace tập trung trong React Admin Console. Workspace là lớp
điều phối UI, không trở thành một domain service mới.

```text
React Profile Workspace
        |
        +-- Profile API
        +-- Config API
        +-- Prompt API
        +-- Rules API
        +-- Incident API
        +-- Operations API
        |
Validation + Transaction + Audit
        |
config/profiles/<profile-id>/ + Git
        |
Deployment compiler + systemd
```

Các API chuyên biệt hiện có tiếp tục là nguồn thực thi. Profile Workspace chỉ
gom chúng vào cùng một ngữ cảnh profile và cung cấp navigation/action rõ ràng.

### 3.2. Nguồn chân lý

Nguồn chân lý cấu hình:

```text
config/profiles/<profile-id>/
```

Dữ liệu vận hành nằm ngoài config bundle và không bị xoá khi xoá profile:

- SQLite database.
- Checkpoint.
- Reports.
- Logs.
- Work directory.
- Lock/runtime artifacts.

Secret chỉ được sửa bằng SSH trên server. Web console chỉ đọc trạng thái
`configured` hoặc `missing`.

### 3.3. Trạng thái profile

Không dùng một trường status duy nhất. Workspace hiển thị ba lớp độc lập:

```text
config       = enabled | disabled
runtime      = active | inactive | failed | unknown
deployment   = applied | pending | failed | unknown
```

Profile mới mặc định `disabled`. Save cấu hình và apply deployment là hai hành
động khác nhau.

## 4. Thiết kế Profile Workspace

### 4.1. Danh sách profile

Danh sách cần hiển thị:

- ID.
- Tên.
- Domain.
- Config state.
- Runtime state.
- Deployment state.
- Mode.
- Analyzer/model.
- Checkpoint.
- Số rule và số rule enabled.
- Lần chạy gần nhất.
- Lỗi gần nhất.

Bộ lọc:

- Domain.
- Enabled/disabled.
- Runtime state.
- Deployment state.
- Mode.
- Analyzer vendor.

Action trên từng dòng:

- Mở workspace.
- Sửa metadata.
- Enable/disable.
- Validate.
- Sync deployment.
- Run probe.
- Reset checkpoint.
- Xem incident.
- Xoá profile.

### 4.2. Tab Tổng quan

Khôi phục metric card của Streamlit cũ và bổ sung trạng thái mới:

- Source adapter/channel/destination.
- Checkpoint và thời gian checkpoint.
- Analyzer vendor/model.
- Rules count, enabled count, critical/high count.
- Catalog count.
- Config/prompt/ruleset tồn tại hay không.
- Mode/schedule.
- Runtime/deployment status.
- Commit và bundle hash.

### 4.3. Tab Nguồn tin & Checkpoint

Hiển thị:

- Source adapter.
- Source channel cấu hình.
- Source channel thực tế sau resolve environment.
- Destination.
- Database path.
- Checkpoint.
- Thời gian checkpoint.

Thao tác:

- Reset checkpoint tới message mới nhất.
- Xác nhận rõ profile đích.
- Hiển thị kết quả job, exit code và lỗi.

Operation checkpoint bắt buộc nhận `profile_id`; không dùng thao tác global mơ
hồ.

### 4.4. Tab Cấu hình & Lập lịch

Các trường chỉnh sửa:

- Tên.
- Domain.
- Mô tả.
- Source channel.
- Destination.
- Enabled/disabled.
- Mode `triggered` hoặc `realtime`.
- Timezone.
- Active days.
- Active hours.
- Trigger interval.
- Micro-batch interval.
- Dispatch policy.
- Overnight report time.
- Morning report time.

Luồng lưu:

1. UI gửi patch theo profile.
2. API validate schema và business rule.
3. Transaction tạo diff.
4. Config bundle được validate đầy đủ.
5. Git commit và audit event được ghi.
6. Profile chuyển sang `deployment=pending`.
7. Quản trị viên chủ động chạy Sync.

### 4.5. Tab Analyzer & Prompts

Hiển thị/chỉnh sửa:

- Analyzer vendor.
- Model.
- Timeout.
- Retry/max attempts.
- Extract prompt.
- Synthesize prompt.
- Đường dẫn file.
- Prompt tồn tại hay không.

Thao tác:

- Xem prompt.
- Chỉnh prompt.
- Validate nội dung.
- Lưu qua config transaction.
- Xem diff/audit.
- Chạy prompt probe với dữ liệu mẫu, không gửi báo cáo thật.

Danh sách vendor phải lấy từ provider registry/capability metadata, không hard-
code MTI/SNI hoặc một vendor cụ thể trong UI.

### 4.6. Tab Rules & Catalogs

Chức năng parity với Security Rules cũ:

- Danh sách rule theo profile.
- Tìm kiếm theo ID/mô tả.
- Lọc theo priority.
- Xem enabled/disabled.
- Thêm rule.
- Sửa rule.
- Bật/tắt rule.
- Xoá rule.
- CVSS minimum.
- Impact terms.
- Security terms.
- Product/vendor catalog.
- Serialize và validate ruleset.
- Hiển thị diff trước commit.

Rules API phải luôn nhận profile ID. Không còn lựa chọn ruleset bằng điều kiện
cứng kiểu MTI/SNI.

### 4.7. Tab Incidents

Hiển thị incident của đúng profile:

- Incident ID.
- Event type.
- Severity.
- First seen/last seen.
- Observation count.
- Revision count.
- Threat actor.
- CVE.
- Target.
- Affected products.
- Evidence summary.
- Source URL/message ID.

Bộ lọc tối thiểu:

- Severity.
- Event type.
- Khoảng thời gian.
- Tìm kiếm theo incident ID/CVE/product.

### 4.8. Tab Operations

Các operation được allowlist:

- Validate profile.
- Sync deployment.
- Enable/disable.
- Start/stop.
- Run probe.
- Reset checkpoint.
- Rebuild runtime unit.
- Xem log lần chạy gần nhất.

Mỗi job hiển thị:

- Profile đích.
- Operation key.
- Risk.
- Confirmation requirement.
- Trạng thái.
- Thời gian bắt đầu/kết thúc.
- Exit code.
- Output đã redaction.
- Error message.

UI không nhận shell command tùy ý và không hiển thị raw output ngoài allowlist.

### 4.9. Tab Audit/History

Hiển thị:

- Người thực hiện.
- Thời gian.
- Loại thay đổi.
- Commit.
- Bundle hash.
- File bị thay đổi.
- Trạng thái validation.
- Deployment state sau thay đổi.

Không đưa secret, credential value hoặc raw token vào audit payload.

## 5. API và domain boundary

Các route hiện có được giữ và mở rộng theo profile scope:

```text
GET    /api/profiles
GET    /api/profiles/{id}
POST   /api/profiles
PUT    /api/profiles/{id}
DELETE /api/profiles/{id}
GET    /api/profiles/{id}/status
```

Các capability chuyên biệt dùng route hiện có nếu đã tồn tại, nhưng response
phải luôn chứa `profile_id` và không được lấy profile từ global mutable state:

```text
GET/PUT  /api/profiles/{id}/config
GET/PUT  /api/profiles/{id}/prompts
GET/PUT  /api/profiles/{id}/rules
GET      /api/profiles/{id}/incidents
GET      /api/profiles/{id}/operations
```

Nếu API cũ đang dùng active profile implicit, phải chuyển sang profile ID rõ
ràng hoặc tạo adapter chuyển tiếp trong một phạm vi ngắn. Không duy trì hai
nguồn chân lý lâu dài.

## 6. An toàn và tính nhất quán

- Validate trước mọi side effect.
- Mỗi mutation tạo Git commit/audit event.
- Config, prompt và rules dùng cùng transaction policy.
- UI hiển thị pending deployment sau khi save.
- Sync là thao tác explicit.
- Không đọc/ghi secret qua web.
- Không xoá dữ liệu vận hành khi xoá profile.
- Stop/disable phải thành công trước khi xoá bundle.
- Lỗi của một profile không làm mất trạng thái profile khác.
- Không có nhánh xử lý riêng cho MTI hoặc SNI.
- Các operation đều nằm trong allowlist.

## 7. Trình tự triển khai

### Giai đoạn 1: Read parity

- Mở rộng profile read model.
- Tổng quan đầy đủ.
- Source/checkpoint metrics.
- Schedule/mode.
- Analyzer/prompt/rules status.
- Runtime/deployment status.
- Incident feed theo profile.

### Giai đoạn 2: Configuration parity

- Sửa metadata/source/destination.
- Sửa mode/schedule.
- Sửa analyzer/model.
- Prompt editor theo profile.
- Rules CRUD và catalogs.
- Validate, diff, Git/audit.

### Giai đoạn 3: Operations parity

- Validate.
- Enable/disable.
- Sync.
- Probe.
- Reset checkpoint theo profile.
- Start/stop.
- Logs/job history.

### Giai đoạn 4: Lifecycle safety

- Tạo profile từ template.
- Xoá profile an toàn.
- Backup bundle.
- Hiển thị diff/history.
- Kiểm tra consistency sau mutation.

## 8. Phạm vi không làm trong lượt này

- Không thêm database quản trị mới.
- Không thêm state manager frontend.
- Không thêm component library.
- Không chỉnh secret qua Admin Console.
- Không thay đổi analyzer interface.
- Không thay đổi pipeline nghiệp vụ ngoài các adapter cần để profile scope.
- Không xây dựng clone/export/import nếu chưa có nhu cầu vận hành cụ thể.

## 9. Tiêu chí nghiệm thu

1. Profile Workspace cung cấp đủ các nhóm chức năng của Streamlit cũ.
2. Mọi thao tác config/prompt/rules đều profile-scoped.
3. Tạo/sửa/lưu đều validate trước side effect và có Git/audit commit.
4. Save không tự động đồng nghĩa với runtime activation.
5. UI phân biệt rõ config, runtime và deployment state.
6. Reset checkpoint không thể tác động nhầm profile.
7. Rules CRUD không phụ thuộc tên MTI/SNI.
8. Incidents hiển thị đúng profile.
9. Secret không xuất hiện trong response, diff, audit hoặc UI value.
10. Xoá profile không xoá database, reports, checkpoint, logs hoặc work data.
11. Xoá bị chặn nếu stop/disable runtime thất bại.
12. Profile mới mặc định disabled và chỉ chạy sau explicit sync.
13. Một lỗi profile không làm hỏng profile khác.
14. Người quản trị mới có thể hiểu và thực hiện toàn bộ luồng qua UI và tài
    liệu vận hành.
