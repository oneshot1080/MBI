# Implementation Plan: Profile CRUD và lifecycle trong Admin Console

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

> **Dành cho agent triển khai:** thực hiện tuần tự từng task. Sau mỗi task chạy
> focused check tương ứng; không chạy production trong plan này.

**Mục tiêu:** Hoàn thiện quản trị profile trong Admin Console: thêm, sửa,
bật/tắt, xoá an toàn và theo dõi trạng thái deployment mà không hard-code MTI,
SNI hay provider.

**Thiết kế:** Tái sử dụng `ProfileConfigTransaction` làm application service
cho bundle lifecycle. API chỉ nhận payload typed/allowlisted; Git và audit vẫn
là side effect trung tâm. Systemd activation dùng operation `sync` hiện có.
React thêm một trang Profiles dùng trực tiếp API hiện có sau khi chuẩn hóa
contract.

**Spec:** `docs/superpowers/specs/2026-09-07-profile-crud-design.md`

## Ràng buộc chung

- Không sửa secret schema hoặc expose secret.
- Không xoá database, checkpoint, reports, logs, work hoặc locks khi xoá
  profile.
- Không thêm dependency, state manager hoặc component library mới.
- Không thêm nhánh riêng cho `mti`, `sni` hoặc Codex.
- `id` bất biến sau create.
- Profile mới mặc định disabled.
- Không đưa `.venv/` vào commit.

---

## Task 1: Chuẩn hóa model và API contract

**Files:**

- Modify: `ui/frontend/src/types.ts`
- Modify: `mbi_api/routes/profiles.py`
- Modify: `ui/frontend/src/api.ts`
- Test: `tests/api/test_mbi_api.py`

### Bước 1: Bổ sung test contract cho create/update

Thêm test tạo profile với `enabled=false`, kiểm tra response có đầy đủ metadata,
commit và bundle hash. Thêm test update metadata và `enabled`, kiểm tra response
trả về object profile nhất quán với GET/list.

### Bước 2: Sửa backend payload

- Parse `enabled` rõ ràng, mặc định `false` khi create.
- Update chỉ nhận `name`, `domain`, `description`, `enabled` và các file bundle
  được route chuyên biệt cho phép.
- Từ chối thay đổi `id` hoặc field không thuộc contract.
- Dùng cùng một serializer cho list/get/create/update để tránh schema lệch.

### Bước 3: Sửa TypeScript

Đưa `Profile` về đúng response thực tế: metadata, `enabled`, status và metrics
tuỳ chọn. Cập nhật return type của `updateProfile` và `deleteProfile`; delete
gửi `{ confirmed: true, actor }` trong body.

### Bước 4: Chạy focused test

```text
pytest -q tests/api/test_mbi_api.py -k profile
```

---

## Task 2: Hoàn thiện transaction lifecycle và delete safety

**Files:**

- Modify: `mbi_api/profile_transactions.py`
- Modify: `mbi_api/routes/profiles.py`
- Test: `tests/api/test_mbi_api.py`
- Test: thêm test transaction nếu logic cần tách khỏi ASGI client

### Bước 1: Viết test hành vi delete

- Delete profile đang active phải bị chặn hoặc được stop/disable thành công
  trước khi xoá bundle.
- Khi systemd control thất bại, profile directory vẫn còn nguyên.
- Khi delete thành công, profile không còn trong discovery nhưng operational
  paths không bị xoá.
- Backup bundle được tạo trước Git removal.

### Bước 2: Tách thao tác systemd thành allowlisted lifecycle helper

Dùng cùng naming convention của `SystemdCompiler` để tính unit theo profile ID.
Chỉ chạy các lệnh stop/disable cố định; không nhận command từ request. Nếu
`systemctl` không tồn tại trong môi trường test, giữ hành vi hiện tại là kiểm
tra được transaction nhưng không giả lập runtime thành active.

### Bước 3: Cập nhật delete transaction

Trình tự bắt buộc:

1. validate ID và tồn tại;
2. kiểm tra unit thuộc profile;
3. stop/disable an toàn;
4. copy bundle sang `.profile-backups/<id>-<timestamp>`;
5. Git remove và commit;
6. audit event;
7. không đụng vào runtime data.

Nếu bất kỳ bước trước commit thất bại, không thực hiện Git removal.

### Bước 4: Chạy focused test

```text
pytest -q tests/api/test_mbi_api.py -k profile
pytest -q tests/configuration/test_profile_discovery.py
```

---

## Task 3: Chuẩn hóa trạng thái runtime/deployment

**Files:**

- Modify: `mbi_api/routes/profiles.py`
- Reuse/modify existing status helper under `ui/_lib/` only if necessary
- Modify: `ui/frontend/src/types.ts`
- Test: `tests/api/test_mbi_api.py`

### Bước 1: Xác định status từ nguồn thật

Profile response phải phân biệt:

- config state: đọc từ manifest;
- runtime state: đọc từ status/telemetry hiện có;
- deployment state: thể hiện applied, pending hoặc failed dựa trên bundle hash
  và deployment/audit state hiện có.

Không suy diễn `active` khi không đọc được systemd.

### Bước 2: Thêm test cho các trạng thái

Kiểm tra profile disabled, profile enabled chưa sync và profile đã sync. Nếu
deployment state hiện tại chưa có storage riêng, dùng trạng thái tối thiểu từ
metadata/audit hiện có, không tạo database mới chỉ cho CRUD.

### Bước 3: Chạy focused API test

```text
pytest -q tests/api/test_mbi_api.py -k 'profile or telemetry'
```

---

## Task 4: Thêm trang Profiles vào React Admin Console

**Files:**

- Add: `ui/frontend/src/pages/ProfilesPage.tsx`
- Modify: `ui/frontend/src/App.tsx`
- Modify: `ui/frontend/src/components/Sidebar.tsx`
- Modify: `ui/frontend/src/api.ts`
- Modify: `ui/frontend/src/types.ts`

### Bước 1: Tạo UI tối thiểu

Trang gồm một bảng profile và form dùng chung cho create/edit. Các field:

- ID chỉ editable khi create;
- name, domain, description;
- enabled toggle;
- runtime/deployment status;
- commit/bundle hash nếu API trả về.

### Bước 2: Nối mutation

- create gọi `api.createProfile`;
- edit gọi `api.updateProfile`;
- delete mở confirmation dialog, giải thích dữ liệu vận hành được giữ lại,
  rồi gọi `api.deleteProfile`;
- sau mutation reload profiles và cập nhật `activeProfile` an toàn.

### Bước 3: Thêm navigation

Thêm tab `Profiles` trong `ActiveTab`, Sidebar và render trong `App`. Không
đưa CRUD vào ConfigPage vì ConfigPage chỉ nên quản lý files, prompts và secrets
status của profile đang chọn.

### Bước 4: Chạy frontend checks

```text
cd ui/frontend
npm run build
```

Nếu package scripts có typecheck riêng, chạy đúng script có sẵn; không thêm
toolchain mới.

---

## Task 5: Kết nối thao tác áp dụng deployment

**Files:**

- Modify: `ui/frontend/src/pages/ProfilesPage.tsx`
- Reuse: `ui/frontend/src/api.ts` operation methods
- Chỉ sửa backend operation route nếu profile lifecycle chưa lọt vào allowlist
- Test: `tests/deployment/test_systemd_compiler.py`
- Test: `tests/api/test_mbi_api.py`

### Bước 1: Kiểm tra compiler inventory

Đảm bảo create/enable thêm profile vào platform inventory và delete/disable
loại profile khỏi inventory sau `sync`. Không thay đổi naming convention hoặc
compiler architecture.

### Bước 2: Thêm action `Áp dụng deployment`

Nút dùng operation `sync` đã allowlist. Không cho nhập systemctl command và
không tự start realtime ngoài policy activation hiện có.

### Bước 3: Cập nhật trạng thái sau operation

Hiển thị job/result hiện có, reload profiles khi thành công và giữ lỗi rõ ràng
khi sync thất bại. Không rollback config Git tự động trong task này.

### Bước 4: Chạy focused deployment test

```text
pytest -q tests/deployment/test_systemd_compiler.py
pytest -q tests/api/test_mbi_api.py -k profile
```

---

## Task 6: Cập nhật tài liệu và kiểm tra tích hợp

**Files:**

- Modify: `docs/architecture.md`
- Modify: `docs/control-and-activation.md`
- Modify: `docs/operations-runbook.md`
- Modify: `docs/README.md` nếu cần liên kết trang mới

Tài liệu hóa:

- profile lifecycle và nguồn chân lý;
- create/edit/enable/disable/delete;
- pending deployment và sync;
- dữ liệu được giữ lại sau delete;
- phục hồi bundle từ `.profile-backups`;
- các lỗi thường gặp và cách kiểm tra bằng SSH.

### Verification cuối

```text
pytest -q tests/api/test_mbi_api.py -k profile
pytest -q tests/configuration/test_profile_bundle.py tests/configuration/test_profile_discovery.py
pytest -q tests/deployment/test_systemd_compiler.py
cd ui/frontend; npm run build
git diff --check
git status --short
```

Chỉ khi các focused checks đạt mới thực hiện review diff và quyết định commit.
Không deploy production trong plan này nếu chưa có yêu cầu riêng.

## Không làm trong task này

- Không đổi analyzer hoặc thêm LLM adapter.
- Không thay đổi Incident Registry.
- Không xóa operational data của profile.
- Không xây RBAC/SSO mới.
- Không tạo migration database riêng cho profile status.
- Không tự động rollback Git hoặc tự động chạy realtime.
