# Nguyên lý và tư duy thiết kế

Phạm vi: MTI_LOCAL chạy trên máy dev Windows tại `D:/MTI_LOCAL`. Mã deployment Linux còn trong repo là capability kế thừa, không phải môi trường hiện hành.

Tài liệu này giải thích **vì sao** codebase được tổ chức như hiện tại. Nó không chỉ liệt kê SOLID hay pattern; mỗi mục gắn nguyên lý với quyết định cụ thể, lợi ích, giới hạn và dấu hiệu cho thấy thiết kế đang bị phá vỡ.

## 1. Ý định của người thiết kế

MBI — MB Intelligence xử lý dữ liệu an ninh mạng và giám sát dịch vụ bằng LLM và có side effect gửi Telegram. Rủi ro chính không nằm ở thuật toán khó mà nằm ở việc:

- bỏ sót message;
- gửi thành công nhưng state ghi sai;
- một thay đổi config âm thầm kích hoạt sai lịch;
- output LLM hợp JSON nhưng sai accounting;
- provider/tooling bên ngoài kéo logic nghiệp vụ vào core;
- người mới không biết đâu là nguồn chân lý.

Vì vậy thiết kế ưu tiên theo thứ tự:

1. **Không mất tin và truy vết được.**
2. **Cấu hình tập trung, fail-fast và audit được.**
3. **Core độc lập provider.**
4. **Thay đổi cục bộ, blast radius nhìn thấy được.**
5. **Operations local có kiểm soát side effects và recovery.**
6. **Tối ưu tốc độ phát triển bằng boundary rõ, không bằng bỏ validation quan trọng.**

Exactly-once không được bảo đảm qua ranh giới Telegram API và local persistence. Thiết kế chủ động chọn at-least-once: duplicate có thể điều tra được tốt hơn một batch bị mất vĩnh viễn.

## 2. Nguyên lý “một nguồn chân lý”

Mỗi loại quyết định chỉ có một owner:

| Quyết định | Owner |
| --- | --- |
| Mode, lịch, timezone | `config/profiles/<id>/service.toml` |
| Component implementation | `config/profiles/<id>/components.toml` + `ComponentRegistry` |
| Provider/model/secret path | `config/profiles/<id>/providers.toml` + environment allowlist |
| Rule và catalog | `config/profiles/<id>/rules.toml` (ví dụ `profiles/mti/rules.toml`) |
| Thứ tự transaction batch | `RunDigest.execute()` |
| Accounting contract | JSON schema + `application/stages.py` |
| Dependency wiring | `composition/` |
| Listener trong phiên Windows | `start.py` + API lifespan + `SessionRealtimeManager` |
| Vị trí nguồn đã commit | checkpoint repository |
| Kết quả từng run | manifest repository |

Nếu cùng một quyết định xuất hiện dưới dạng logic ở hai owner, người thay đổi sẽ phải nhớ đồng bộ bằng tay. Đó là drift. Ví dụ xấu là vừa cấu hình lịch trong TOML vừa hard-code calendar trong `deploy.sh`.

## 3. Clean Code được hiểu như thế nào

Clean Code ở đây không đồng nghĩa với nhiều class hoặc file ngắn tuyệt đối. Nó có nghĩa:

- tên phản ánh ngôn ngữ nghiệp vụ: `Checkpoint`, `DeliveryReceipt`, `RunManifest`;
- function có một lý do thay đổi chính;
- side effect nằm ở boundary và có thứ tự rõ;
- dữ liệu quan trọng có type thay vì truyền dict vô danh;
- lỗi được chuyển thành taxonomy ổn định;
- caller đọc được ý định mà không cần biết transport;
- comment giải thích **lý do/ràng buộc**, không kể lại syntax;
- duplication chỉ được loại khi hai đoạn thật sự chia sẻ cùng một concept.

Ví dụ ordering rút gọn (các bước stage được lược bỏ):

```python
with store.transaction() as unit:
    # Stage mutations, run, outbox intent and checkpoint together.
    unit.checkpoints.put(checkpoint)
    unit.commit()
await dispatcher.drain()
```

Thứ tự thể hiện invariant. Tách đoạn này thành helper mơ hồ như `finish_run()` có thể làm code ngắn hơn nhưng che mất ý nghĩa transaction; đó không phải cải thiện Clean Code.

## 4. SOLID trong codebase

### 4.1 Single Responsibility Principle

Một module/class nên có một lý do chính để thay đổi:

| Thành phần | Lý do thay đổi hợp lệ |
| --- | --- |
| `RunDigest` | business order của một batch thay đổi |
| `AnalysisPipeline` | stage hoặc accounting policy thay đổi |
| `CodexCliAnalyzer` | cách gọi/mapping Codex CLI thay đổi |
| `TelegramMessageSource` | Telethon/source API thay đổi |
| `TelegramReportPublisher` | Telegram Bot delivery thay đổi |
| `SQLiteOperationalStore` | persistence checkpoint/incident/outbox thay đổi |
| `SessionRealtimeManager` | startup/retry/cancellation của profile workers thay đổi |
| `ApplicationFactory` | cách lắp object graph thay đổi |

Dấu hiệu vi phạm:

- một adapter quyết định message nào quan trọng;
- renderer commit checkpoint;
- CLI dựng trực tiếp Telegram/Codex client;
- config loader mở HTTP session;
- một file sửa đồng thời vì rule, provider và deployment thay đổi.

### 4.2 Open/Closed Principle

Core mở cho implementation mới qua port/registry nhưng đóng với việc sửa consumer:

```text
config components.analyzer = "new-provider"
       │
registry.analyzers.register("new-provider", builder)
       │
ApplicationFactory resolve Analyzer
       │
RunDigest vẫn gọi Analyzer.extract/synthesize
```

Thêm analyzer đúng cách không sửa `RunDigest`, renderer, publisher hay source. Tuy nhiên OCP không có nghĩa mọi thứ phải plugin hoá. Thứ tự pipeline hiện cố định có chủ ý; thêm stage là thay đổi contract, phải sửa pipeline và validation công khai.

### 4.3 Liskov Substitution Principle

Mọi implementation của port phải giữ semantic contract, không chỉ đúng chữ ký:

- `MessageSource.fetch_after(cp)` chỉ trả ID lớn hơn checkpoint và theo dữ liệu nguồn;
- `ReportPublisher.publish()` chỉ trả receipt khi mọi phần bắt buộc đã gửi;
- `CheckpointStore.commit()` không được lùi checkpoint;
- `Analyzer` phải account đủ expected IDs;
- `ReportStore.write()` phải trả path của artifact đã ghi được.

Contract tests bảo vệ hành vi thay thế. Một publisher “thành công” sau khi chỉ gửi summary nhưng bỏ document là vi phạm LSP dù type checker vẫn pass.

### 4.4 Interface Segregation Principle

Port được tách theo capability:

- operation batch chỉ cần `MessageSource`;
- realtime cần thêm `RealtimeMessageSource`;
- tool sample cần `RecentMessageSource`;
- tool unread chỉ cần `UnreadMessageSource`.

Không ép một fake test hoặc provider batch phải triển khai listener không dùng. Khi interface phình lên vì một use case mới, ưu tiên tạo capability Protocol mới rồi compose, thay vì thêm method vào port phổ quát.

### 4.5 Dependency Inversion Principle

Application sở hữu abstraction, adapter phụ thuộc abstraction đó. `RunDigestDependencies` nhận port; nó không import Telegram, Codex hoặc filesystem. Concrete object chỉ xuất hiện trong `composition/builtins.py` và factory.

DIP giúp:

- test use case bằng fake nhỏ;
- đổi provider mà không đổi transaction invariant;
- xem dependency graph ngay từ constructor/dataclass;
- tránh service locator ẩn ở runtime.

Dấu hiệu vi phạm rõ nhất là import `mbi.adapters...` từ `domain/` hoặc `application/`.

## 5. Các design pattern đang dùng

### 5.1 Ports and Adapters

**Vấn đề:** Telegram, Codex, HTTP và filesystem thay đổi theo API/tooling; invariant business phải ổn định.

**Áp dụng:** port trong application, adapter trong `adapters/`, composition root nối hai phía.

**Lợi ích:** boundary rõ, test độc lập, provider không xâm nhập domain.

**Trade-off:** thêm type và wiring. Chỉ đáng dùng cho boundary thật; không tạo port cho helper nội bộ không có khả năng thay implementation hoặc cần fake.

### 5.2 Strategy

**Áp dụng:** `TriggeredRuntime`/`RealtimeRuntime` và `ImmediateDispatchPolicy`/`MicroBatchDispatchPolicy`.

**Ý định:** mode và dispatch algorithm thay đổi độc lập với `RunDigest`.

**Dấu hiệu dùng đúng:** chọn strategy ở composition/deployment từ config; use case không có chuỗi `if mode`.

**Trade-off:** lifecycle khác nhau vẫn cần compiler/validation riêng. Strategy không xoá nhu cầu kiểm tra tính tương thích của config.

### 5.3 Factory + Registry

**Áp dụng:** `ApplicationFactory`, `ComponentRegistry`, `NamedRegistry`.

**Ý định:** tập trung object construction và cho phép thêm implementation bằng key có validation.

**Quy tắc:** registry là object cục bộ, không mutable global; duplicate key fail; unknown key fail ngay khi build.

**Trade-off:** string key là public config contract. Đổi tên key cần migration config và thông báo vận hành.

### 5.4 Repository

**Áp dụng:** SQLite operational checkpoint/run/incident/outbox repositories và filesystem report adapter.

**Ý định:** core nói bằng operation nghiệp vụ (`commit`, `write_manifest`, `write`) thay vì JSON/path/fsync.

**Trade-off:** repository phải bảo toàn durability semantic. Fake in-memory không chứng minh atomic write; cần contract/integration test cho adapter thật.

### 5.5 Decorator

**Áp dụng:** `RetryingAnalysisBackend` bọc Codex backend; logging wrapper ở Telegram publisher.

**Ý định:** retry/logging là concern cắt ngang, không phải logic model hay delivery transaction.

**Quy tắc:** decorator không được đổi semantic thành công. Retry chỉ lặp operation retryable và có giới hạn.

### 5.6 State Machine

**Áp dụng:** lifecycle realtime.

**Ý định:** không cho flush, shutdown hoặc reconnect ở trạng thái bất hợp lệ.

**Trade-off:** chỉ cần cho lifecycle có nhiều transition. Batch one-shot đủ rõ bằng control flow, không cần state machine hình thức.

### 5.7 Policy Object và Value Object

`AnalysisPolicy`, `BatchWindow`, `ProductionConfig`, `Checkpoint` đóng gói dữ liệu có nghĩa và bất biến. Chúng làm dependency/policy explicit, dễ hash/audit và tránh truyền primitive rời rạc.

Không nhét service method hoặc client hạ tầng vào policy object; chúng là dữ liệu tin cậy, không phải service locator.

### 5.8 Template Method ở mức use case

`RunDigest.execute()` định nghĩa skeleton ổn định của batch; port cung cấp từng bước biến đổi. Không dùng inheritance vì composition rõ hơn và Python Protocol đủ cho substitutability.

### 5.9 Null Object có chủ đích

`ImmediateDispatchPolicy.flush()` trả tuple rỗng và `flush_interval = None`, giúp runtime không cần `if policy_name`. Đây là hành vi hợp lệ, không phải `None` mơ hồ.

### 5.10 Composition Root

`composition/application.py` và `composition/builtins.py` là nơi concrete object graph được dựng. Pattern này gom mọi quyết định construction vào một boundary có thể đọc và kiểm tra, để CLI/use case không tự chọn provider. Composition Root được phép phụ thuộc cả abstraction lẫn implementation; các layer còn lại không có đặc quyền đó.

## 6. Config-driven không có nghĩa “mọi thứ là config”

Đưa một quyết định vào config khi:

- operator cần thay đổi giữa các deployment;
- giá trị là policy/deployment selection, không phải thuật toán;
- có thể validate trước side effect;
- có owner và default/constraint rõ;
- thay đổi không phá invariant.

Giữ trong code khi:

- đó là thứ tự transaction operational và drain outbox sau commit;
- đó là security boundary như environment allowlist;
- đó là accounting invariant;
- nhiều lựa chọn chưa có use case thật;
- config hoá sẽ biến lỗi compile/test thành lỗi runtime.

Ví dụ: `messages_per_batch` là config hợp lý; cho phép tùy ý tách checkpoint khỏi transaction mutations/outbox là sai thiết kế.

## 7. Thiết kế lỗi

Lỗi được phân theo boundary:

| Exception | Exit code | Owner xử lý đầu tiên |
| --- | ---: | --- |
| `ConfigError` | 10 | config/startup |
| `StateError` | 20 | state/lock/recovery |
| `SourceError` | 30 | Telegram source/network |
| `AnalysisError` | 40 | Codex/schema/output |
| `ValidationError` | 50 | application contract |
| `DeliveryError` | 60 | Telegram publisher |
| lock đang giữ | 75 | operator/scheduler |
| lỗi không phân loại | 1 | developer |

Boundary adapter phải chuyển exception thư viện thành taxonomy này và redact secret. Application không bắt mọi lỗi để tiếp tục mù quáng; nó ghi manifest failure rồi fail rõ ràng để worker status/operator nhìn thấy.

## 8. Thiết kế consistency và durability

### Checkpoint

- là source position đã commit, không phải “ID cuối đã đọc thử”;
- commit bình thường monotonic;
- update có lock riêng;
- SQLite persistence trong transaction operational; atomic replace thuộc filesystem adapter lịch sử;
- rebase là maintenance operation rõ ràng, không phải nhánh ẩn trong commit.

### Run lock

Một lock bao trùm toàn batch để session realtime, manual run và recovery script không cùng xử lý một checkpoint. Fail-fast thay vì chờ vô hạn giúp operator phát hiện duplicate trigger.

### Manifest

Manifest là write-ahead audit trail ở mức ứng dụng. Nó không phải log thay thế; log kể điều đã xảy ra, manifest biểu diễn trạng thái nghiệp vụ có cấu trúc.

### Delivery

Telegram requests không nằm trong transaction SQLite. Operational branch commit mutations/run/outbox intent/checkpoint trước rồi drain và lưu receipts. Checkpoint không chứng minh report đã giao. `delivered_uncommitted` còn có ý nghĩa ở legacy path; không áp thứ tự của path đó lên SQLite local.

## 9. Thiết kế bảo mật

- Message nguồn là untrusted evidence.
- Prompt nằm trong profile bundle hoặc shared fallback, không lấy từ source channel.
- Rule projection chỉ lấy từ config đã validate.
- Codex chạy ephemeral, bỏ user config/rules, environment allowlist và sandbox read-only.
- File input/rule/schema/result được giới hạn permission.
- stderr bị giới hạn độ dài và redact secret.
- Environment interpolation chỉ cho path/variable được allowlist.
- Process local chạy bằng Windows user hiện tại, Console bind loopback. Các directive hardening Linux còn trong deployment code không tự áp dụng trên Windows.
- Tài liệu và log không chứa secret hoặc message content.

Không coi sandbox LLM là lớp bảo vệ duy nhất. Schema, validation, permission, state ordering và operator policy tạo defense in depth.

## 10. Nguyên tắc tối ưu khả năng thay đổi

Một thay đổi tốt có hình dạng:

```text
new implementation
  + contract test
  + một registry registration
  + một config selector
  + focused documentation update
```

Một thay đổi có mùi:

```text
new provider
  → sửa CLI
  → sửa RunDigest
  → sửa renderer
  → thêm if/else ở nhiều package
  → copy secret handling
```

Trước khi thêm abstraction, trả lời:

1. Có ít nhất hai behavior thật sự khác nhau không?
2. Caller cần biết điều gì tối thiểu?
3. Semantic contract thay thế là gì?
4. Failure nào phải được chuẩn hoá?
5. Config key có trở thành public contract không?
6. Test nào chứng minh implementation thay thế được?

Nếu chưa trả lời được, ưu tiên code cụ thể, rõ ràng và dễ extract sau.

## 11. Anti-pattern bị cấm

- Service locator/global registry mutable.
- Đọc `os.environ` rải ngoài configuration/composition boundary.
- Dict/string primitive đi xuyên nhiều layer thay domain type.
- Adapter tự quyết định rule/priority/checkpoint.
- Nới schema/validator để chấp nhận output thiếu ID.
- Catch `Exception` rồi tiếp tục như thành công.
- Commit checkpoint tách khỏi mutations/run/outbox intent của operational transaction.
- Sửa SQLite trong `data/<profile>/` bằng editor hoặc xóa state để xử lý lỗi provider.
- Dùng systemd/deploy.sh làm thao tác vận hành Windows.
- Copy một use case cho triggered và realtime thay vì dùng chung `RunDigest`.
- Tạo tài liệu mới để né cập nhật tài liệu owner hiện có.
- Giữ plan/spec hoàn tất trong handbook active khiến người mới phải phân biệt bằng suy đoán.

## 12. Tiêu chuẩn review thiết kế

Reviewer phải trả lời được:

- Trách nhiệm mới thuộc layer nào và vì sao?
- Core có import implementation mới không?
- Public contract và invariant có thay đổi không?
- Config có strict validation và activation semantics rõ không?
- Side effect xảy ra ở đâu, có retry/durability/rollback thế nào?
- Error được map vào taxonomy nào?
- Blast radius qua GitNexus gồm flow nào?
- Focused test nào chứng minh behavior, contract test nào chứng minh substitutability?
- Operator cần biết lệnh/path/trạng thái mới nào?
- Handbook owner nào phải cập nhật?

Một thiết kế không được duyệt chỉ vì “test pass”; test phải bảo vệ đúng ý định và invariant được nêu ở trên.

## 13. Khi nào chấp nhận đánh đổi

Tốc độ phát triển quan trọng. Không cần tạo abstraction, mock hoặc test cho mọi helper. Có thể chấp nhận triển khai cụ thể khi phạm vi nhỏ và dễ đảo ngược. Không được đánh đổi các điểm sau:

- accounting đủ message;
- delivery/checkpoint ordering;
- config validation trước side effect;
- secret isolation;
- mutual exclusion;
- code/config recovery và backup/restore state;
- khả năng xác định mode/lịch active.

Đây là ranh giới giữa “test vừa đủ” và “bỏ kiểm soát vận hành local”.

## 14. Schema-driven configuration

Config UI là adapter của configuration contract, không phải nơi tự định nghĩa
nghiệp vụ. TOML và application loader vẫn là nguồn sự thật; `config_bundle.py`
chỉ cung cấp metadata, kiểu control, requiredness và lựa chọn an toàn để UI có
thể render nhất quán.

Nguyên tắc áp dụng:

- Một renderer `ConfigFieldEditor` phục vụ mọi file TOML.
- Metadata `@title`, `@description`, `@doc` là tài liệu hiển thị cho operator.
- Enum phải có options rõ ràng; options của component lấy từ registry, không
  hard-code lại ở React.
- Frontend gửi giá trị typed; backend kiểm tra key, type, options và profile
  path trước khi transaction.
- `update_toml_parameters` thay giá trị tại chỗ để giữ comment và layout.
- Profile không được nhìn thấy field/option chỉ tồn tại ở profile khác.

### Khi nào cần mở rộng schema

Nếu key mới chỉ là string, integer, number, boolean hoặc list string, parser có
thể tự suy ra control. Nếu key có tập lựa chọn hữu hạn, bắt buộc đặc biệt, hoặc
cần control như `time`, phải thêm một entry vào `CONFIG_FIELD_SCHEMA` và test
contract tương ứng. Không tạo component UI riêng cho từng file cấu hình.
