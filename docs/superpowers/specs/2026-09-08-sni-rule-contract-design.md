# SNI Rule Contract and Verified Incident Design

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

## Goal

Làm cho Service Intelligence (SNI) phân loại phản ánh dịch vụ bằng rule,
bằng chứng và contract do chính profile SNI sở hữu. Severity, deduplication
và UI phải truy vết được về rule đã khớp; MTI không thay đổi về nghiệp vụ.

## Scope and non-goals

Trong phạm vi:

- Sửa trường hợp một phản ánh đơn lẻ bị gán `critical` như sự cố diện rộng.
- Dùng rule decision làm nguồn duy nhất cho severity của incident mới.
- Hiển thị incident legacy, nhưng gán severity `Chưa xác định` nếu không có
  rule decision lịch sử.
- Tạo contract trích xuất riêng cho SNI, xác thực tại application và render
  đúng ý nghĩa nghiệp vụ tại UI.
- Cho phép cấu hình/kiểm chứng dedup theo từng rule SNI.
- Áp dụng cơ chế profile-owned summary contract cho output của Monitoring
  pipeline ở cả MTI và SNI.

Không trong phạm vi:

- Không re-analyze, thay thế hay suy diễn lại rule cho dữ liệu lịch sử.
- Không tạo event type, taxonomy hay schema nghiệp vụ dùng chung giữa MTI/SNI.
- Không xây correlation engine đếm phản ánh từ nhiều người dùng để tự suy luận
  một outage.
- Không đổi lịch trigger 10 phút hoặc `messages_per_batch = 20` trong thay đổi
  này; chỉ bổ sung khả năng quan sát duration nếu chưa có.
- Không thay đổi prompt, schema, template, renderer hay workflow của Báo cáo AI
  vận hành. Đây là một workflow khác Monitoring pipeline.

## Architecture

`mbi` tiếp tục là framework chung. Profile SNI cung cấp prompt, schema,
catalog, rule policy và các nhãn hiển thị riêng. Application không biết
"outage", "giao dịch" hay "phản ánh" nghĩa gì; nó chỉ thực thi các ràng buộc
được khai báo trong policy snapshot của rule đã khớp.

```text
SNI configuration + schema + prompt
  -> Telegram observations
  -> analyst extraction proposal
  -> generic contract/rule-policy validation
  -> IncidentResolver (severity, identity, TTL, revision)
  -> SQLite decision snapshot
  -> API/Admin Console presentation
```

MTI đi qua cùng flow nhưng dùng config/schema/prompt MTI hiện hữu. Không có
import, catalog hay rule ID của SNI trong MTI.

## Profile-owned summary contract

Summary của Monitoring pipeline không còn là chuỗi tự do duy nhất do analyst
tạo. Mỗi `synthesis.schema.json` của profile công bố custom metadata
`x-mbi-summary`: danh sách component bắt buộc, thứ tự và template tiếng Việt
để ghép thành câu. Framework đọc metadata này, xác thực `summary_components`
từ analyst, rồi tự tạo `Finding.summary`. Metadata là profile-owned; framework
không biết ý nghĩa nghiệp vụ của component.

| Profile | Required summary components |
|---|---|
| MTI | `subject`, `technical_change`, `impact`, `status` |
| SNI | `service`, `symptom`, `scope`, `status` |

Ví dụ template MTI có thể ghép: `{subject}: {technical_change}. {impact}
Tình trạng: {status}.` Template SNI có thể ghép: `{service}: {symptom}.
Phạm vi: {scope}. Trạng thái: {status}.` Analyst phải dùng `chưa xác nhận`
khi source không hỗ trợ dữ liệu thay vì bỏ component hoặc tự suy đoán.

Contract này chỉ áp dụng cho `Finding.summary`, Incident card và digest
Telegram của Monitoring pipeline. Báo cáo AI vận hành sử dụng prompt/cơ chế
riêng và tuyệt đối không đọc hoặc ghi `summary_components`.

## SNI extraction contract

SNI schema định nghĩa dữ liệu có cấu trúc sau trong observation. Đây là
contract của profile SNI, không được thêm vào schema MTI.

| Field | Type | Meaning | UI mapping |
|---|---|---|---|
| `service` | string hoặc empty | Dịch vụ/kênh có trong catalog SNI | Dịch vụ |
| `symptom` | string hoặc empty | Triệu chứng chuẩn hóa do SNI định nghĩa | Triệu chứng |
| `scope` | `individual`, `multiple_users`, `widespread`, `unknown` | Phạm vi ảnh hưởng được nguồn hỗ trợ | Phạm vi |
| `reporter` | string hoặc empty | Nguồn/phía phản ánh, ví dụ Google Play | Nguồn phản ánh |
| `evidence_message_ids` | unique integer array | Message IDs thuộc batch làm bằng chứng | Không render trực tiếp |
| `identity_by_rule` | object | Chỉ chứa key identity rule đó yêu cầu | Dedup |

`vendors_products` và `victims` có thể vẫn tồn tại để tương thích contract
framework, nhưng UI SNI không dùng chúng để dựng badge Dịch vụ/Đối tượng.
Chuỗi câu phản ánh dài hoặc reporter không được phép hiển thị như product hay
target.

## Rule admission and severity

### Invariants

1. Mức độ của incident mới là mức cao nhất trong các rule decision đã lưu.
2. Không có rule decision => UI trả `UNKNOWN`; bản dịch là `Chưa xác định`.
3. Rule `critical` có thể khai báo điều kiện admission bắt buộc; thiếu một
   điều kiện làm observation không được khớp rule đó.
4. Mọi evidence message ID phải thuộc input batch. Evidence không hợp lệ là
   lỗi contract của analyst, không được tiếp tục sang resolver.

### SNI policy

`service-outage-critical` được diễn giải chính xác là sự cố có phạm vi
`widespread`. Nội dung kiểu một người dùng "app bị văng", "không đăng nhập
được" hoặc review Google Play không được khớp rule này nếu nguồn không nói
rõ ảnh hưởng diện rộng/toàn hệ thống/nhiều người dùng hoặc có xác nhận chính
thức.

Thêm một rule SNI dành cho lỗi ứng dụng đơn lẻ, với priority `medium` và
criteria phù hợp. Tên đề xuất: `individual-app-stability-issue`. Rule này
không suy diễn outage và chỉ nhận observation có `scope = individual` hoặc
`unknown` với bằng chứng trực tiếp.

Policy phải được biểu diễn bằng ràng buộc generic của RuleDefinition, ví dụ
`required_observation_values = { scope = ["widespread"] }`. Framework chỉ
kiểm tra equality/membership; profile SNI sở hữu key `scope` và các giá trị
hợp lệ. Không tạo enum outage dùng chung trong Python.

## Deduplication and revision policy

Dedup vẫn là policy theo rule. Bật nó chỉ khi identity mapping của rule đã
được review; UI và loader từ chối policy enabled với identity field không có
trong schema profile.

| SNI rule | enabled | identity fields | TTL | Material update |
|---|---:|---|---:|---|
| `service-outage-critical` | true | `service`, `symptom` | 4h | `scope` tăng, khôi phục, nguồn có thẩm quyền |
| `transaction-failure-high` | true | `service`, `symptom` | 12h | trạng thái giao dịch/khôi phục |
| `customer-complaint-high` | true | `service`, `symptom` | 24h | phạm vi tăng hoặc nguồn có thẩm quyền |
| `account-access-issue` | true | `service`, `symptom` | 24h | phạm vi tăng hoặc khôi phục |
| `individual-app-stability-issue` | true | `service`, `symptom` | 24h | phạm vi tăng |
| `service-feedback-suggestion` | false | — | — | — |

`scope` là material fact riêng của SNI. Chuyển `individual -> multiple_users`
hoặc `multiple_users -> widespread` tạo revision; cùng identity trong TTL mà
không có diễn biến mới là duplicate. Danh sách authoritative sources của rule
được giữ trống cho đến khi administrator cấu hình danh sách domain được tin
cậy; không tự coi Google Play/Google News là authoritative.

## Persistence and legacy data

Các bảng decision/snapshot hiện có là nguồn truy vết chính. Không backfill
bằng suy đoán.

- Incident có ít nhất một `observation_rule_decisions` dùng severity từ rule
  snapshot đã lưu.
- Incident không có decision được gắn `legacy_rule_trace_missing = true` tại
  read model, không cần migration ghi dữ liệu.
- UI hiển thị severity `Chưa xác định` và dòng `Dữ liệu lịch sử chưa có rule
  trace`.
- Khi một observation mới có decision liên kết vào incident cũ, severity từ
  đó trở đi lấy rule decision; legacy data vẫn giữ nguyên audit trail.

## UI requirements

### Rule administration

Form create/edit dùng cùng một component và hiển thị một nhóm `Dedup / TTL`.
Các identity fields/material fact types là multi-select lấy từ metadata schema
của profile hiện hành; không có text area nhập technical key tự do. Khi tắt
dedup, các control liên quan bị disabled nhưng giá trị nháp được giữ lại.

Rule list hiển thị summary: enabled state, priority, dedup on/off, TTL và
identity fields. Save phải trả lỗi cụ thể nếu policy không hợp lệ.

### Incident list

SNI card chỉ hiển thị các badge `Dịch vụ`, `Triệu chứng`, `Phạm vi`, `Nguồn
phản ánh` từ fields SNI. Raw generic entities chỉ còn dùng với MTI.

Card phải hiển thị:

- `Rules matched` với rule IDs/description hoặc trạng thái legacy.
- Severity từ rule decision, hoặc `Chưa xác định` cho legacy.
- Quyết định incident gần nhất: new, duplicate, material update,
  authoritative update hoặc uncertain.
- Link Telegram nguồn khi source có public link/canonical link.

Không cần thêm một trang quản trị dedup riêng.

## Error handling

- Analyst trả scope sai enum, message ID ngoài batch, rule ID unknown hoặc
  thiếu required identity => fail chunk với lỗi contract rõ ràng; không tạo
  incident severity cao từ payload sai.
- Loader từ chối `dedup.enabled = true` khi fields không tồn tại trong metadata
  profile/schema, TTL không hợp lệ hoặc rule admission policy không hợp lệ.
- Read model fail-safe khi database cũ chưa có bảng decision: trả legacy
  marker, không trả priority legacy làm severity.

## Acceptance criteria

1. Tin "MBBank Mobile App thường xuyên bị thoát" từ Google Play không thể
   thành `critical` nếu không có scope widespread được chứng minh.
2. Một incident không có rule decision hiện `Chưa xác định` và legacy notice.
3. SNI badge không thể render reporter hoặc cả câu phản ánh thành Product.
4. Rule edit/create chỉ cho chọn identity/material keys mà SNI schema công bố.
5. Duplicate cùng `service + symptom` trong TTL bị suppress; scope tăng tạo
   revision mới.
6. MTI extraction, UI và rule policy tiếp tục qua regression test không đổi.
7. Tất cả input contract mới có tests focused; không cần chạy batch production
   để xác nhận trước deploy.
