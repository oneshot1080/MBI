# Thiết kế MBI Profile-First và Control Plane trung lập

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

Ngày: 2026-09-06  
Trạng thái: Đã được người quản lý duyệt trong phiên thiết kế  
Phạm vi: kiến trúc profile, cấu hình, state, deployment, Admin Console, migration production và tài liệu

## 1. Mục tiêu

Tái cấu trúc hệ thống thành nền tảng **MBI — MB Intelligence** thực sự trung lập:

- **MTI — MB Threat Intelligence** là profile tình báo mối đe doạ;
- **SNI — Service Intelligence** là profile giám sát phản ánh, khiếu nại và vấn đề dịch vụ của MB;
- MTI và SNI là dữ liệu/cấu hình triển khai, không phải khái niệm bị hard-code trong platform core;
- profile mới được thêm mà không sửa application core;
- Admin Console là control plane tập trung cho mọi profile;
- analyzer hiện tại là Codex nhưng có thể thay độc lập theo profile qua Ports and Adapters;
- Incident Registry chạy `enforce` cho cả MTI và SNI;
- production state được chuyển sang các đường dẫn đã chốt mà không reset checkpoint hoặc đọc lại backlog.

## 2. Nguyên tắc bắt buộc

1. Không có profile mặc định ngầm.
2. Mọi operation nghiệp vụ phải chỉ rõ `profile_id`.
3. Mỗi profile có một nguồn cấu hình duy nhất và tự chứa đầy đủ runtime policy.
4. Profile không chia sẻ database, lock, work directory, report directory hoặc systemd unit.
5. Platform chỉ chia sẻ code runtime, schema, template và provider credential khi được cấu hình.
6. Core không được chứa nhánh `if profile == "mti"` hoặc `if profile == "sni"`.
7. Core và deployment compiler không được phụ thuộc Codex; Codex chỉ tồn tại trong analyzer adapter và config của adapter đó.
8. Secret không được đọc hoặc sửa qua Admin Console.
9. Config fail-fast trước side effect.
10. Incident uncertainty phải fail-open; không được suppress tin không chắc chắn.

## 3. Kiến trúc mục tiêu

```text
MBI Control Plane
  Admin API + React SPA + persistent Job/Audit Store
                         │
                         ▼
MBI Core
  domain + application ports + configuration
  composition root + deployment compiler
          │                         │
          ▼                         ▼
Profile runtime A             Profile runtime B
config/state/units riêng      config/state/units riêng
```

Ba vùng trách nhiệm:

- **Control plane:** khám phá profile, quản trị config/prompt/rule, quan sát state và kích hoạt operation qua API được allowlist.
- **Core:** use case và invariant trung lập provider/profile.
- **Profile runtime:** một deployment target độc lập được dựng hoàn toàn từ bundle của profile.

Python distribution và package được đổi từ tên MTI-specific sang `mbi`. CLI chuẩn là:

```text
python -m mbi <command> --profile <profile-id>
```

Không giữ alias tương thích `mti_digest` sau khi migration hoàn tất.

## 4. Cấu trúc cấu hình và nguồn chân lý

Loại bỏ `config/channel_profiles.json`, `DEFAULT_PROFILES` và mọi registry profile hard-code.

```text
config/
├── platform.toml
├── schema/
├── templates/profile/
└── profiles/
    └── <profile-id>/
        ├── profile.toml
        ├── service.toml
        ├── runtime.toml
        ├── components.toml
        ├── providers.toml
        ├── pipeline.toml
        ├── resilience.toml
        ├── retention.toml
        ├── incidents.toml
        ├── rules.toml
        └── prompts/
            ├── extract.md
            └── synthesize.md
```

`config/profiles/*/profile.toml` là nguồn duy nhất để khám phá profile. Nó sở hữu tối thiểu:

- `id`, `name`, `domain`, `description`;
- `enabled`;
- phiên bản contract của profile bundle.

Mỗi profile tự chứa đầy đủ config. Không có runtime inheritance từ default dùng chung. Schema, typed model và template tạo profile được dùng chung nhưng không tham gia merge config lúc runtime.

Việc thêm profile mới chỉ tạo một thư mục đúng contract. Platform scan, validate ID/path uniqueness rồi đưa profile vào CLI, Admin Console và deployment inventory.

## 5. Component và analyzer independence

Mỗi profile tự chọn:

- `MessageSource`;
- `Analyzer`;
- `ReportRenderer`;
- `ReportPublisher`;
- `OperationalStore`;
- dispatch/runtime policy.

Lựa chọn dùng key trong `components.toml` và được resolve qua registry tại composition root. Unknown hoặc duplicate key phải fail trước khi kết nối nguồn hay ghi state.

Analyzer được chọn độc lập theo profile. Ví dụ MTI có thể dùng Codex trong khi SNI dùng provider khác. Credential/runtime của provider có thể dùng chung giữa các profile nhưng không được đưa vào domain model.

Chỉ Codex adapter được phép biết:

- Codex CLI;
- `CODEX_HOME`;
- model/argument đặc thù Codex;
- sandbox và output normalization đặc thù Codex.

Core, profile discovery và systemd compiler chỉ biết analyzer port và adapter runtime requirements trung lập.

## 6. Runtime topology

Shared platform:

```text
/var/lib/mbi/runtime/
/var/lib/mbi/providers/<provider-id>/
/var/lib/mbi/admin/jobs.sqlite
/etc/mbi/mbi.env
```

MTI:

```text
/var/lib/mti-state.sqlite
/var/lib/mti/work/
/var/lib/mti/reports/
/var/lib/mti/locks/
```

SNI:

```text
/var/lib/sni/sni-state.sqlite
/var/lib/sni/work/
/var/lib/sni/reports/
/var/lib/sni/locks/
```

Các path phải được khai báo rõ trong `runtime.toml`; core không suy diễn từ ID và không có special case cho hai path trên.

Mỗi operational database chỉ chứa dữ liệu một profile:

- checkpoint;
- run/manifest;
- incident và revision;
- observation và decision;
- delivery outbox.

Loader phải từ chối hai profile enabled có database, lock, work hoặc report path trùng nhau.

## 7. Scheduling và systemd

Tên unit:

```text
mbi-<profile-id>.service
mbi-<profile-id>.timer
mbi-<profile-id>-realtime.service
mbi-<profile-id>-overnight.service
...
```

Unit luôn gọi CLI bằng `--profile <id>`. Không còn `mti-digest.*`, `mti-admin` hoặc mô tả MTI trong compiler dùng chung.

Lịch production ban đầu:

| Profile | Mode | Ngày | Khung giờ | Interval |
| --- | --- | --- | --- | --- |
| MTI | triggered | Thứ Hai–Thứ Sáu | 07:00–18:00 | 60 phút |
| SNI | triggered | Thứ Hai–Thứ Sáu | 08:00–19:00 | 10 phút |

Mỗi profile có lịch và topology unit riêng. Thay đổi config profile có hiệu lực từ batch kế tiếp của chính profile đó sau activation thành công.

## 8. Hai phạm vi deployment

### 8.1 Platform code/runtime deployment

- stage shared runtime mới;
- validate tất cả profile enabled với runtime mới;
- compile toàn bộ deployment inventory;
- nếu bất kỳ profile nào không tương thích, không switch shared runtime;
- switch và rollback là transaction toàn nền tảng.

### 8.2 Profile config activation

- chỉ validate bundle của profile đích;
- compile unit của profile đích;
- không dừng hoặc thay state/unit của profile khác;
- với triggered mode, áp dụng từ batch bắt đầu tiếp theo;
- lỗi MTI không được dừng SNI và ngược lại.

## 9. Incident Registry ở chế độ enforce

Cả MTI và SNI dùng `incidents.mode = "enforce"` trong file riêng của profile.

```text
Analyzer
  → ObservationFeatures + evidence
Application IncidentResolver
  → new / duplicate / material_update / uncertain
OperationalStore
  → persist transaction
Renderer
  → enforce projection
```

Analyzer không được tạo `incident_id`, truy cập store hoặc quyết định suppression.

Projection policy:

- `new`: hiển thị;
- `duplicate`: suppress;
- `material_update`: hiển thị và nêu delta;
- `uncertain`: hiển thị đầy đủ;
- cùng URL hoặc cùng nội dung từ cùng nguồn: suppress;
- bài mới từ nguồn có thẩm quyền về incident cũ: `authoritative_confirmation`;
- KEV, public PoC, active exploitation, patch/workaround, thay đổi phạm vi/tác động hoặc nạn nhân/sản phẩm mới: material update.

Lịch sử incident đã thu thập trong shadow được migrate nguyên trạng và trở thành baseline cho batch enforce đầu tiên.

## 10. Admin Console là control plane tập trung

Control plane phải quản lý mọi profile, không có profile mặc định. Endpoint nghiệp vụ thiếu `profile_id` phải trả lỗi.

API được tổ chức theo profile scope:

```text
/api/profiles
/api/profiles/{profile_id}/status
/api/profiles/{profile_id}/config
/api/profiles/{profile_id}/prompts
/api/profiles/{profile_id}/rules
/api/profiles/{profile_id}/incidents
/api/profiles/{profile_id}/reports
/api/profiles/{profile_id}/operations
```

Dashboard nền tảng tổng hợp service/timer, checkpoint, unread estimate, run gần nhất, incident/outbox/job, config hash và component selection của mọi profile.

Config/prompt/rule mutation:

```text
validate input
  → write staging
  → load toàn bundle profile
  → validate schema/semantic/path
  → atomic replace
  → một Git commit
  → audit event
  → chờ activation có chủ đích
```

Admin Console không được đọc hoặc sửa secret. Nó chỉ hiển thị tên biến và trạng thái `configured`/`missing`. System administrator phải SSH để sửa `/etc/mbi/mbi.env`.

Không cho frontend gửi shell command tự do. Operation phải nằm trong registry allowlist và được phân loại read-only, safe, state-changing hoặc destructive. Job store ghi profile, actor, operation identity, thời gian, exit code và output đã redact.

## 11. Tạo và xoá profile

Tạo profile qua Admin Console:

1. validate ID và uniqueness;
2. dựng toàn bộ thư mục từ template MBI trung lập trong staging;
3. ghi bundle self-contained;
4. load và validate bundle;
5. atomic move vào `config/profiles/<id>`;
6. commit toàn bộ file trong một Git commit;
7. không tự activate;
8. operator chạy activation riêng để tạo unit.

Xoá profile yêu cầu unit đã dừng, state/report đã backup và confirmation rõ. Không profile nào được hard-code là không thể xoá.

## 12. Migration production

Nguồn hiện tại:

- MTI database: `/var/lib/mti-digest/mti-state.sqlite`;
- SNI database: `/var/lib/mti-digest/sni/mti-state.sqlite`;
- report/work/locks nằm dưới cây `/var/lib/mti-digest` cũ.

Cutover:

1. xác nhận commit và trạng thái unit hiện hành;
2. dừng unit cũ và mọi unit MBI mới;
3. backup config, database, reports và unit;
4. copy/migrate MTI database tới `/var/lib/mti-state.sqlite`;
5. copy/migrate SNI database tới `/var/lib/sni/sni-state.sqlite`;
6. chuyển report lịch sử vào profile directory mới;
7. validate schema version, checkpoint, row count, canonical hash và outbox;
8. deploy shared runtime mới;
9. validate cả hai profile với database đã migrate;
10. cài và enable unit `mbi-mti.*`, `mbi-sni.*`, `mbi-admin`;
11. probe và chạy một batch thật cho từng profile;
12. xác nhận Telegram receipt, checkpoint, incident và outbox;
13. disable/remove unit cũ khỏi active topology;
14. giữ `/var/lib/mti-digest` làm backup không còn được runtime tham chiếu.

Không reset checkpoint, không bootstrap lại và không đọc lại backlog. Nếu migration một profile lỗi thì profile đó không được activate. Nếu shared runtime không tương thích thì rollback toàn bộ platform deployment.

## 13. Error handling và guardrail

- Config/profile/path conflict: fail trước side effect.
- Unknown component: fail tại composition.
- Analyzer output thiếu accounting/evidence: fail batch.
- Incident resolution uncertain hoặc lỗi có thể cô lập: fail-open ở projection, lưu reason code.
- Pending outbox: drain trước khi nhận batch mới.
- Ambiguous delivery: không tự resend; yêu cầu operator xử lý theo runbook.
- Profile operation không tồn tại hoặc thiếu ID: trả lỗi rõ, không fallback.
- Profile state không readable/writable đúng quyền: profile readiness fail, profile khác không bị dừng.
- Secret không tồn tại: báo tên biến thiếu, không in giá trị.

## 14. Kiểm thử vừa đủ

Focused gates:

1. profile discovery và bundle validation;
2. không có default/hard-coded MTI/SNI trong core;
3. composition và analyzer/source/publisher selection;
4. database/work/report/lock isolation;
5. incident enforce và authoritative-source semantics;
6. systemd compiler đa profile;
7. Admin API bắt buộc profile scope;
8. config mutation atomic Git transaction;
9. state/report migration;
10. docs traceability;
11. một acceptance flow cho MTI và một cho SNI.

Không mở rộng test cho helper không liên quan. Accounting, outbox ordering, migration và secret boundary không được giản lược.

## 15. Tài liệu active sau triển khai

- `README.md`: entry point, thuật ngữ MBI/MTI/SNI và trạng thái production;
- `docs/README.md`: bản đồ handbook;
- `docs/architecture.md`: core, profile boundary, control plane, state và data flow;
- `docs/design-principles.md`: Ports and Adapters, SOLID và pattern;
- `docs/control-and-activation.md`: discovery, deploy scopes, systemd và activation;
- `docs/operations-runbook.md`: migration, deploy, rollback, enforce và incident response;
- `docs/software-design-learning.md`: recipe thêm profile/analyzer/source/publisher/stage/rule/config;
- `docs/incident-registry-spec.md`: semantics incident hiện hành.

Tài liệu Streamlit, plan/spec đã hoàn tất, đường dẫn filesystem state cũ và tuyên bố MTI là default phải bị loại khỏi handbook active.

## 16. Tiêu chí nghiệm thu production

- Repository và docs không còn platform dependency vào MTI/SNI/Codex.
- MTI database active là `/var/lib/mti-state.sqlite`.
- SNI database active là `/var/lib/sni/sni-state.sqlite`.
- Database/report migration giữ nguyên checkpoint và lịch sử shadow.
- Cả hai profile chạy `incidents.mode = "enforce"`.
- `mbi-mti.timer` active đúng lịch 07:00–18:00/60 phút.
- `mbi-sni.timer` active đúng lịch 08:00–19:00/10 phút.
- Unit cũ không còn active/enabled.
- Probe và batch thật của từng profile thành công ở đúng destination.
- Outbox không còn `pending` hoặc `ambiguous` sau xác nhận.
- Admin Console quản lý được state, activity, config, prompt và rule của cả hai profile.
- Admin Console không đọc/sửa secret.
- Backup và rollback artefact được kiểm tra tồn tại trước khi đóng cutover.

## 17. Ngoài phạm vi

- Tách MBI thành microservices.
- Cho phép tải analyzer plugin tuỳ ý từ UI.
- Quản lý secret qua trình duyệt.
- Exactly-once xuyên Telegram transport.
- Giữ compatibility alias cho package, CLI hoặc systemd unit MTI cũ sau cutover.
