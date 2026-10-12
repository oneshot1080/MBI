# Thiết kế quản lý vòng đời profile trong Admin Console

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

Ngày: 2026-09-07  
Trạng thái: Đã được người quản lý duyệt trong phiên thiết kế  
Phạm vi: thêm, sửa, bật/tắt và xoá profile qua control plane MBI

## 1. Mục tiêu

Hoàn thiện tính năng quản lý profile trong Admin Console để quản trị viên có
thể tạo, sửa, bật/tắt và xoá profile mà không phải sửa file trực tiếp. Tính
năng phải dùng lại transaction engine, profile discovery, deployment compiler
và operation allowlist hiện có.

Profile là đơn vị cấu hình và triển khai độc lập. MBI, MTI và SNI không được
được đối xử đặc biệt trong code CRUD; mọi profile hợp lệ đều đi cùng một luồng.

## 2. Quyết định thiết kế

### 2.1. Nguồn chân lý

- `config/profiles/<profile-id>/profile.toml` là nguồn chân lý cho metadata và
  trạng thái `enabled`.
- Mọi thay đổi được validate trước side effect, ghi Git commit và audit event.
- `id` là định danh bất biến sau khi tạo. Muốn đổi ID phải tạo profile mới,
  kiểm tra dữ liệu rồi xoá profile cũ.
- Secret không thuộc CRUD API và chỉ được sửa qua SSH trên server.

### 2.2. Trạng thái xoá

Xoá profile là thao tác cấu hình, không phải xoá dữ liệu vận hành:

1. yêu cầu xác nhận rõ ràng;
2. kiểm tra và dừng các unit runtime của profile;
3. disable các unit/timer của profile;
4. tạo backup bundle cấu hình;
5. xoá profile khỏi registry/Git;
6. giữ nguyên database, checkpoint, reports, logs, work và locks dưới runtime
   path của profile;
7. ghi audit event.

Nếu stop/disable thất bại, toàn bộ thao tác xoá phải dừng trước khi xoá bundle.
Không hard-code MTI/SNI và không xoá đệ quy dữ liệu `/var/lib/<profile>`.

### 2.3. Kích hoạt deployment

CRUD cấu hình và kích hoạt deployment là hai bước có thể quan sát riêng:

- create/update/delete tạo trạng thái `pending deployment`;
- operation `sync` hiện có là cơ chế áp dụng deployment;
- UI không nhận hoặc thực thi lệnh systemd tùy ý;
- compiler sinh unit từ danh sách profile enabled và tự loại bỏ unit stale;
- lỗi của một profile phải được báo cáo riêng, không làm mất state profile
  khác.

Profile mới mặc định `disabled` để tránh tự chạy khi chỉ mới tạo cấu hình.
Quản trị viên bật profile rồi chủ động áp dụng deployment.

## 3. API contract

Giữ các route hiện có:

```text
GET    /api/profiles
GET    /api/profiles/{id}
POST   /api/profiles
PUT    /api/profiles/{id}
DELETE /api/profiles/{id}
GET    /api/profiles/{id}/status
```

### Create

Payload tối thiểu:

```json
{
  "id": "sni",
  "name": "Service Intelligence",
  "domain": "Service Intelligence",
  "description": "...",
  "enabled": false,
  "actor": "admin"
}
```

API phải normalize và validate ID bằng rule hiện tại. Template được stage vào
thư mục tạm, load/validate toàn bộ bundle, sau đó atomically replace và commit.

### Update

Cho phép sửa `name`, `domain`, `description` và `enabled`. Không cho đổi `id`.
Các file config, prompt và rules tiếp tục dùng các màn hình chuyên biệt hiện
có; endpoint CRUD không nhận arbitrary path ngoài bundle contract.

Response của create/update dùng cùng schema `Profile`, gồm commit và bundle
hash khi có.

### Delete

Payload bắt buộc:

```json
{
  "confirmed": true,
  "actor": "admin"
}
```

Response phải cho biết commit, backup path logic và việc dữ liệu vận hành được
giữ lại. Không trả secret hoặc nội dung credential.

### Profile status

Status trả ba lớp độc lập:

```json
{
  "config": "enabled",
  "runtime": "active",
  "deployment": "applied"
}
```

Khi không thể kiểm tra systemd, runtime/deployment phải là trạng thái không
xác định hoặc lỗi có giải thích, không suy diễn thành `active`.

## 4. Frontend

Thêm tab `Profiles` trong Sidebar và `ProfilesPage` trong React SPA.

Màn hình gồm:

- bảng profile: ID, tên, domain, enabled, runtime, deployment;
- form tạo profile;
- form sửa metadata và bật/tắt;
- hộp xác nhận xoá, nêu rõ dữ liệu vận hành vẫn được giữ;
- hiển thị commit/bundle hash và lỗi validation;
- nút refresh sau mutation;
- nếu xoá profile đang chọn, chọn profile còn lại hoặc để trạng thái chưa chọn.

Tái sử dụng `api.createProfile`, `api.updateProfile` và `api.deleteProfile`,
nhưng sửa payload/response type cho đúng API. Không thêm state manager hoặc
component library mới.

## 5. Phạm vi file dự kiến

Backend:

- `mbi_api/profile_transactions.py`
- `mbi_api/routes/profiles.py`
- helper status/deployment hiện có nếu cần

Frontend:

- `ui/frontend/src/api.ts`
- `ui/frontend/src/types.ts`
- `ui/frontend/src/App.tsx`
- `ui/frontend/src/components/Sidebar.tsx`
- `ui/frontend/src/pages/ProfilesPage.tsx`

Kiểm thử và tài liệu:

- test transaction/API profile lifecycle;
- test frontend build/typecheck;
- `docs/architecture.md`;
- `docs/control-and-activation.md`;
- `docs/operations-runbook.md`;
- tài liệu onboarding nếu cần liên kết quy trình mới.

Không thay đổi schema secret, analyzer adapter, pipeline nghiệp vụ hoặc dữ
liệu SQLite trong task này.

## 6. Trình tự triển khai

1. Chuẩn hóa model/response API và payload `enabled`.
2. Hoàn thiện transaction lifecycle, đặc biệt stop/disable trước delete và
   backup trước Git removal.
3. Bổ sung status mapping và trạng thái pending deployment.
4. Tạo UI Profiles, nối với API và xử lý profile đang được chọn.
5. Nối nút áp dụng với operation `sync` allowlist hiện có.
6. Cập nhật tài liệu và chạy kiểm tra focused.

## 7. Tiêu chí nghiệm thu

- Tạo profile hợp lệ tạo đúng bundle, validate được và có Git/audit commit.
- ID trùng, ID sai hoặc bundle sai bị từ chối trước khi thay đổi registry.
- Update metadata và enabled chỉ thay đổi profile đích.
- Delete không chạy khi stop/disable unit thất bại.
- Delete thành công không xoá database, reports, checkpoint hoặc logs.
- Profile bị xoá không còn trong discovery và deployment inventory sau sync.
- UI hiển thị đúng lỗi, trạng thái và profile mới mà không cần reload trang.
- Không có nhánh xử lý riêng cho `mti` hoặc `sni`.
- Không expose hoặc ghi secret vào response, Git diff hay audit payload.
