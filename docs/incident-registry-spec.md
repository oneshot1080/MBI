# Đặc tả Incident Registry và loại trùng xuyên batch

## 1. Trạng thái và mục tiêu

- Trạng thái: đã triển khai và đang chạy ở chế độ `incidents.mode = "enforce"` cho MTI và SNI.
- Phạm vi: MBI modular monolith theo kiến trúc profile-first; mỗi profile có registry và SQLite store độc lập.
- Mục tiêu chính: người quản trị không phải đọc lại cùng một vụ việc khi nhiều nguồn đăng lại ở các batch khác nhau.
- Nguyên tắc an toàn: chỉ loại khi đủ bằng chứng; mọi trường hợp không chắc chắn tiếp tục được phân tích và giữ lại.

Hệ thống phải phân biệt bốn khái niệm:

1. `Message`: một tin Telegram hoặc bài báo cụ thể.
2. `Observation`: các đặc trưng và tuyên bố được trích từ một message.
3. `Incident`: một vụ việc tồn tại xuyên nguồn và xuyên batch.
4. `IncidentRevision`: một thay đổi có ý nghĩa đối với incident đã biết.

Tên gọi vận hành “cache sự việc” chỉ khả năng ghi nhớ và đối chiếu xuyên batch. Dữ liệu
này là incident registry bền vững, có audit và migration; không phải cache có thể xóa
tùy ý hoặc tái tạo mà không ảnh hưởng quyết định suppression.

Ví dụ: hai báo cùng đưa tin ransomware XYZ tấn công Công ty ABC là hai observation của một incident. Nếu bài sau chỉ nhắc lại dữ kiện cũ thì bị loại. Nếu bài sau bổ sung việc đánh cắp 200 GB dữ liệu thì tạo revision mới.

## 2. Quyết định thiết kế đã chốt

### 2.1 Chính sách đầu ra

| Tình huống | Quyết định |
| --- | --- |
| Không khớp incident đã biết | Tạo incident mới và đưa vào báo cáo |
| Khớp incident cũ, có dữ kiện mới | Tạo material revision và đưa phần thay đổi vào báo cáo |
| Khớp incident cũ, không có dữ kiện mới, nguồn thông thường | Ghi thêm observation/source và loại khỏi báo cáo |
| Khớp incident cũ, không có dữ kiện mới, nguồn có thẩm quyền | Ghi nguồn và tạo một dòng xác nhận ngắn |
| Không chắc về identity hoặc material delta | Không loại; cho đi tiếp qua pipeline |

Nguồn có thẩm quyền được xác định bởi config và metadata đã kiểm chứng, không dựa duy nhất vào nhận định của LLM. Nhóm mặc định dự kiến gồm CISA/CERT, nhà cung cấp, chính nạn nhân, cơ quan thực thi pháp luật và nguồn chính thức do operator khai báo.

### 2.2 Vòng đời incident

- CVE/advisory có định danh ổn định được liên kết bằng định danh đó.
- Với tấn công, ransomware, breach hoặc campaign, cùng actor và victim không đủ để mặc định là cùng incident.
- Một cuộc tấn công xuất hiện sau thời gian dài mặc định là incident mới, trừ khi nguồn thể hiện rõ đó là cập nhật hoặc diễn biến tiếp theo.
- Không merge hai incident chỉ vì title hoặc từ khóa giống nhau. Exact canonical URL hoặc
  content hash chỉ được deduplicate cùng một source observation; nó không tự chứng minh
  hai sự việc khác nguồn là cùng incident.

### 2.3 Trách nhiệm của Codex

Codex chỉ trích xuất `ObservationFeatures` và evidence. Codex không:

- cấp `incident_id`;
- quyết định cuối cùng new/update/duplicate;
- quản lý alias lâu dài;
- sở hữu nguồn có thẩm quyền;
- ghi incident registry.

Không thêm `suggested_relation` trong mô hình single-LLM hiện tại. Khái niệm này chỉ có giá trị nếu sau này có một LLM correlation riêng được cung cấp candidate incidents.

### 2.4 Matching và lifecycle TTL

Resolver so khớp theo thứ tự bảo thủ: exact stable identifier; sau đó tới các
identity fields do rule khai báo. Cùng actor và victim
không đủ để tự động gộp. Nhiều candidate hoặc bằng chứng continuation không rõ ràng phải
trả `UNCERTAIN` và fail-open.

Lifecycle TTL là policy riêng của rule, tính theo timestamp nguồn; giá trị
`unlimited` không hết hạn. TTL chỉ là cửa sổ đối chiếu, không phải retention.

TTL và threshold là typed config có constraint. Exact URL/content hash vẫn có thể nhận
ra repost cũ, nhưng incident ngoài cửa sổ của rule không được suppress nếu không
có identity/evidence đủ mạnh.

### 2.5 Một nguồn trạng thái duy nhất

Không thêm incident database song song với `state.json`. Toàn bộ operational state được chuyển sang một SQLite database duy nhất:

```text
/var/lib/mti-state.sqlite (config MTI; symlink tới `/var/lib/mti/mti-state.sqlite`) hoặc `/var/lib/sni/sni-state.sqlite`
├── checkpoint
├── runs
├── observations
├── incidents
├── incident_revisions
├── incident_sources
└── delivery_outbox
```

Checkpoint, incident mutations, run state và outbox phải được commit trong cùng một SQLite transaction. JSON state cũ chỉ được dùng làm input cho migration/backup, không được dual-write sau activation.

## 3. Kiến trúc mục tiêu

```text
Telegram MessageSource Adapter
        |
        v
Application PreFilter
        |-- high-confidence duplicate --> stage observation mutation
        `-- new/uncertain -------------> Codex Analyzer Adapter
                                              |
                                              v
                                      ObservationFeatures
                                              |
                                              v
Application IncidentResolver
        |-- new incident
        |-- material update
        |-- authoritative confirmation
        |-- duplicate observation
        `-- uncertain/fail-open
                                              |
                                              v
Report Renderer -> report artifact
        |
        v
SQLite transaction: incident state + checkpoint + run + outbox
        |
        v
Outbox Dispatcher -> Telegram Publisher -> durable delivery receipts
```

Luồng thực tế phải tách hai mức loại trùng:

1. **Pre-Codex:** chỉ loại duplicate rất chắc chắn bằng exact identifier, canonical URL/content hash, actor-victim anchors đã biết và similarity vượt ngưỡng bảo thủ.
2. **Post-Codex, pre-report:** dùng `ObservationFeatures` có evidence để tính material delta. Duplicate nhận ra ở đây có thể đã tốn một lần Codex nhưng không xuất hiện lại trong báo cáo; dữ liệu này giúp các batch sau loại sớm hơn.

## 4. Mô hình domain/application

### 4.1 ObservationFeatures

Contract trích xuất cho mỗi message tối thiểu gồm:

```text
identifiers          CVE, GHSA, advisory ID và định danh tương đương
actors               threat actor, ransomware group
malware
victims
vendors/products
event_time
facts[]              type, value, claim status, evidence
impact               disruption, exfiltration, affected scope
exploitation         PoC, public exploit, active exploitation, KEV
source_role
confidence
matched_rule_ids    rule IDs hợp lệ trong snapshot của batch
identity_by_rule    đặc trưng chuẩn hóa theo từng rule
```

Mọi fact dùng để tạo revision hoặc loại duplicate phải có evidence tham chiếu nội dung nguồn. Application không được dựa vào text do Codex suy diễn mà không có evidence.

### 4.2 IncidentDecision

Application trả một trong các quyết định:

```text
NEW_INCIDENT
MATERIAL_UPDATE
DUPLICATE_OBSERVATION
AUTHORITATIVE_CONFIRMATION
UNCERTAIN
```

`UNCERTAIN` luôn fail-open: message không bị loại.

### 4.3 Material delta

Các thay đổi sau mặc định là material:

- PoC mới hoặc exploit công khai;
- được thêm vào CISA KEV;
- exploitation chuyển sang active/in-the-wild;
- patch/workaround mới;
- victim hoặc affected product mới;
- xác nhận data exfiltration, leak publication hoặc loại dữ liệu mới;
- phạm vi ảnh hưởng, số bản ghi, dung lượng dữ liệu hoặc tác động vận hành mới;
- attribution, IOC/TTP hoặc trạng thái phục hồi mới;
- xác nhận chính thức làm thay đổi claim từ `unverified` sang `confirmed`.

Danh sách material fact types là policy nằm trên từng rule và được lưu cùng policy snapshot. TTL cũng là cửa sổ riêng từng rule, không phải retention. Không cho phép operator thay đổi các invariant giao dịch như thứ tự commit.

## 5. Persistence và transaction

### 5.1 SQLite là authoritative operational store

Repository adapter SQLite hiện thực các capability application cần, thay vì để application biết table hoặc SQL:

- `CheckpointRepository`
- `RunRepository`
- `IncidentRepository`
- `ObservationRepository`
- `DeliveryOutboxRepository`
- `OperationalUnitOfWork`

Một unit of work commit nguyên tử:

```text
observations
+ incident/revision/source mutations
+ run manifest
+ delivery outbox item
+ checkpoint
```

Nếu bất kỳ phần nào lỗi, transaction rollback và checkpoint không tiến.

### 5.2 Delivery outbox

Thay vì yêu cầu Telegram thành công trước checkpoint, application ghi report delivery intent vào outbox trong transaction. Runtime luôn drain outbox chưa hoàn thành trước khi nhận batch mới.

Outbox lưu riêng trạng thái summary và document. Nếu summary đã gửi nhưng document lỗi, lần retry chỉ gửi document.

Telegram là external boundary nên không thể bảo đảm exactly-once tuyệt đối khi request đã được chấp nhận nhưng response bị mất. Mục tiêu là:

- không xử lý lại source batch chỉ vì delivery retry;
- không mất report;
- không gửi lại phần đã có receipt bền vững;
- ghi nhận rõ delivery ambiguity để operator xử lý.

### 5.3 Artifact

Markdown report tiếp tục nằm ở report directory nhưng chỉ là artifact. SQLite giữ metadata, hash, path và delivery state; artifact không phải nguồn trạng thái chính.

## 6. Phạm vi thay đổi

### 6.1 Domain

Thêm các immutable model:

- `ObservationFeatures`
- `ObservationFact`
- `Incident`
- `IncidentRevision`
- `IncidentDecision`
- `IncidentMutationPlan`
- `AuthorityClassification`

Không đưa SQLite, SQL, Codex schema hoặc Telegram type vào domain.

### 6.2 Application

Thêm:

- `IncidentPreFilter`: loại duplicate có độ chắc chắn rất cao trước Codex;
- `IncidentResolver`: chuẩn hóa identity, tìm candidate và tính fact delta;
- `IncidentPolicy`: threshold, material fact types và lifecycle rule đã validate;
- `OperationalUnitOfWork` port;
- outbox dispatch use case;
- bước staging/commit incident mutations trong `RunDigest`.

Sửa pipeline để chỉ gửi các message còn lại vào analyzer và vẫn accounting mọi input message ID.

### 6.3 Analyzer contract và Codex adapter

- Mở rộng extraction schema để trả `ObservationFeatures` cho từng message.
- Giữ nguyên nguyên tắc account mỗi message ID đúng một lần.
- Validate enum, identifier, evidence, confidence và fact value trước khi tạo domain object.
- Codex adapter chỉ map transport JSON sang domain output; không truy cập incident store.

### 6.4 Adapters

- Thêm SQLite operational-state adapter.
- Thêm migration reader cho JSON checkpoint/manifests cũ; reader này không nằm trên runtime path sau activation.
- Mở rộng Telegram source metadata đủ để xác định canonical URL/source domain khi có thể.
- Publisher nhận outbox item và cập nhật receipt thông qua application port.

### 6.5 Composition và config

- Đăng ký SQLite store trong `ComponentRegistry`.
- Production config chọn duy nhất SQLite operational state.
- Thêm config có schema cho authoritative sources, thresholds, alias và `shadow/enforce` rollout mode.
- Mọi default và constraint được validate trước side effect.

### 6.6 Runtime/deployment

- Runtime drain pending outbox trước batch mới.
- Migration chạy khi service/timer đã dừng và có backup.
- Activation không dual-write JSON/SQLite.
- Rollback chỉ được phép trước khi runtime mới tạo transaction production đầu tiên, hoặc phải dùng migration ngược được kiểm chứng.

### 6.7 Reporting và vận hành

Báo cáo thêm counters:

```text
input messages
pre-Codex suppressed
Codex analyzed
new incidents
material updates
authoritative confirmations
duplicate observations
uncertain observations
```

Material update chỉ trình bày phần thay đổi. Authoritative confirmation chỉ là một dòng ngắn. Duplicate thông thường không xuất hiện trong nội dung báo cáo.

Runbook phải có hướng dẫn inspect incident, explain suppression, drain/retry outbox, backup/restore SQLite và chuyển shadow sang enforce.

## 7. Ngoài phạm vi

- Dual-LLM correlation và `suggested_relation`.
- Vector database hoặc embedding model nặng.
- Microservice/message broker bên ngoài.
- Chỉnh sửa, merge hoặc xoá incident trực tiếp qua Admin Console; giao diện hiện chỉ phục vụ tra cứu và audit.
- Tự động merge khi confidence thấp.
- Exactly-once delivery tuyệt đối qua Telegram.
- Dynamic plugin discovery ngoài registry đã kiểm soát.

## 8. Tuân thủ kiến trúc

| Nguyên tắc/pattern | Mức mục tiêu | Cách bảo đảm |
| --- | --- | --- |
| Ports and Adapters | Đầy đủ | Domain/application chỉ biết port; SQLite, Codex và Telegram nằm trong adapters |
| Dependency Inversion | Đầy đủ | Resolver và use case phụ thuộc `OperationalUnitOfWork`/repository protocol |
| Composition Root | Đầy đủ | Chỉ composition chọn SQLite và concrete resolver dependencies |
| Config-based | Đầy đủ có kiểm soát | Source authority, threshold và rollout mode là typed config; transaction invariant nằm trong code |
| SRP | Đầy đủ | Codex trích feature; resolver quyết định; repository persist; publisher deliver |
| OCP | Cao | Thêm matcher/policy hoặc state adapter qua registry/port, không sửa provider-neutral domain flow ngoài extension point |
| LSP | Cao | Adapter phải vượt contract tests chung và bảo toàn transaction/durability semantics |
| ISP | Đầy đủ | Tách read candidate, stage mutation, transaction và outbox capability; không tạo god repository |
| Repository | Đầy đủ | SQL/schema bị che sau semantic operations |
| Unit of Work | Bắt buộc | Checkpoint, incident, run và outbox commit trong một SQLite transaction |
| Strategy/Policy | Đầy đủ | Matching thresholds, material fact policy và rollout behavior là object có contract rõ |
| Fail-open safety | Bắt buộc | Uncertain hoặc resolver lỗi không được làm mất message khỏi phân tích |
| Single source of truth | Bắt buộc | Không dual-write JSON/SQLite; SQLite là operational authority duy nhất |
| Auditability | Bắt buộc | Mỗi quyết định lưu reason, confidence, matched anchors, fact delta và source refs |

Architecture gates bảo vệ các điều kiện sau:

- domain/application không import `sqlite3` hoặc adapter;
- chỉ composition chọn concrete operational store;
- Codex adapter không import incident repository;
- mọi suppression decision có audit reason;
- production config không chọn hai state store.

## 9. Rollout

Ba giai đoạn dưới đây đã được thực hiện; production hiện ở giai đoạn enforce.

### Giai đoạn 1: state foundation — hoàn tất

- Tạo SQLite schema và migration.
- Chuyển checkpoint/manifests sang SQLite.
- Bật outbox nhưng chưa suppression.
- Xác nhận không dual-write và transaction rollback đúng.

### Giai đoạn 2: shadow mode — hoàn tất

- Codex trả ObservationFeatures.
- Resolver ghi quyết định và incident history.
- Báo cáo vẫn giữ tin như hiện tại.
- Suppression counter và audit reason được ghi nhưng không thay đổi report projection.
- So sánh quyết định với dữ liệu thực tế qua vài batch.

### Giai đoạn 3: enforce mode — đang active

- Bật loại high-confidence duplicate từ batch tiếp theo.
- Bật material update và authoritative confirmation rendering.
- `UNCERTAIN` tiếp tục fail-open.

## 10. Tiêu chí chấp nhận

1. Hai báo đăng lại cùng vụ ransomware XYZ tấn công ABC ở hai batch: bài thứ hai không xuất hiện lại, nhưng source được lưu.
2. Nguồn chính thức xác nhận cùng incident mà không thêm fact: báo cáo chỉ có một dòng xác nhận.
3. Bài sau bổ sung exfiltration, PoC, KEV hoặc active exploitation: tạo revision và báo phần thay đổi.
4. Cùng actor/victim xuất hiện sau thời gian dài mà không có bằng chứng continuation: tạo incident mới.
5. Identity hoặc delta không chắc chắn: message không bị suppress.
6. Transaction lỗi ở bất kỳ bước local-state nào: checkpoint, incident, run và outbox đều không commit.
7. Summary đã có receipt nhưng document lỗi: retry chỉ document.
8. Sau activation không có runtime write vào `state.json` hoặc manifest JSON cũ.
9. Một operator có thể giải thích vì sao message bị loại chỉ từ audit data, không cần đọc source code.

## 11. Rủi ro chính

| Rủi ro | Biện pháp |
| --- | --- |
| False duplicate làm mất cập nhật | Ngưỡng bảo thủ, evidence bắt buộc, uncertain fail-open, shadow mode |
| Alias actor/victim sai | Alias có provenance, không auto-merge confidence thấp |
| Migration mất state | Stop service, backup, import validation, atomic activation |
| SQLite và artifact lệch | DB là authority; artifact có hash/path và có thể nhận diện orphan |
| Delivery retry trùng | Receipt theo từng phần, outbox, ghi delivery ambiguity |
| Schema Codex phình lớn | Feature schema có enum/allowlist; không đưa toàn incident registry vào prompt |

## 12. Bằng chứng triển khai

- Cấu hình active của mỗi profile đặt `incidents.mode = "enforce"` trong `config/profiles/<id>/incidents.toml`.
- `SQLiteOperationalStore` là nguồn operational state duy nhất cho checkpoint, run, outbox, observation và incident.
- Admin Console cung cấp dữ liệu incident/audit để operator giải thích quyết định suppression.
- Kiểm tra trạng thái thật bằng `sudo -n ./deploy.sh sample inspect-db`; không ghi số lượng động vào tài liệu.
