# Học tập và mở rộng hệ thống

Tài liệu này vừa là giáo trình nhập môn cho người mới, vừa là playbook thay đổi codebase. Mục tiêu không phải học thuộc tên pattern mà là biết **đặt thay đổi vào đúng boundary, bảo vệ đúng invariant và chỉ chạy lượng test tương xứng với rủi ro**.

## 1. Kết quả học tập

Sau khi hoàn thành lộ trình, một developer phải có thể:

- giải thích vì sao domain/application không import Telegram hoặc Codex;
- lần theo một message từ source tới checkpoint;
- phân biệt config policy với business invariant;
- thêm một implementation mà không sửa consumer;
- nhận ra vi phạm SRP, ISP, DIP và LSP trong code thực;
- chọn Strategy, Adapter, Repository, Factory/Registry, Decorator hoặc State Machine đúng lúc;
- thay rule/config/LLM contract theo đúng thứ tự;
- xác định test tối thiểu cần chạy và bằng chứng production cần thu.

## 2. Lộ trình đọc code cho người mới

Không đọc repository theo thứ tự alphabet. Đọc từ abstraction cao xuống implementation:

### Buổi 1: hiểu ngôn ngữ và use case

1. `README.md`.
2. `mti_digest/domain/models.py`.
3. `mti_digest/application/ports.py`.
4. `mti_digest/application/run_digest.py`.
5. `tests/application/test_run_digest.py`.

Câu hỏi tự kiểm tra:

- Checkpoint biểu diễn gì?
- Vì sao manifest `delivered` được ghi trước checkpoint?
- Khi không có message, trạng thái nào được tạo?
- Dry-run khác run thật ở bước nào?

### Buổi 2: hiểu analysis contract

1. `application/stages.py`.
2. `application/analysis_pipeline.py`.
3. `schemas/extraction.schema.json`, `schemas/synthesis.schema.json`.
4. `prompts/extract.md`, `prompts/synthesize.md`.
5. `adapters/analysis/codex.py`.
6. test pipeline/analyzer contract.

Câu hỏi:

- Expected message IDs được đưa vào schema ở đâu?
- Normalizer làm gì và validator làm gì?
- Vì sao không tin JSON đúng schema là đã đúng nghiệp vụ?

### Buổi 3: hiểu composition và config

1. `config/production.toml` và từng include.
2. `configuration/models.py`.
3. `configuration/loader.py`.
4. `composition/registry.py`.
5. `composition/builtins.py`.
6. `composition/application.py`.

Câu hỏi:

- Config key nào trở thành public contract?
- Secret nào được phép interpolate và ở path nào?
- Concrete adapter được tạo ở đâu?

### Buổi 4: hiểu vận hành

1. `runtime/triggered.py` và `runtime/realtime.py`.
2. `deployment/systemd_compiler.py`.
3. `cli.py`.
4. `deploy.sh`.
5. `docs/control-and-activation.md` và runbook.

Câu hỏi:

- Scheduler nằm ở Python hay systemd?
- Deploy loại bỏ unit mode cũ bằng cách nào?
- Config mới có hiệu lực khi nào?

## 3. Cách dùng GitNexus khi học hoặc sửa

Trước thay đổi không hiển nhiên:

1. kiểm tra index: `node .gitnexus/run.cjs status`;
2. nếu stale: `node .gitnexus/run.cjs analyze`;
3. query concept/flow thay vì chỉ tìm filename;
4. xem context của symbol owner;
5. chạy impact upstream để thấy caller trực tiếp và gián tiếp;
6. sau sửa, xem diff/affected flow rồi chọn focused test.

Không dùng GitNexus thay việc đọc source. Graph trả lời “liên quan ở đâu”; source/test trả lời semantic chính xác.

## 4. Học Clean Code qua MTI

### Tên biểu diễn ý định

`last_processed_message_id` rõ hơn `offset`; `delivered_uncommitted` rõ hơn `partial`; `RunDigestDependencies` rõ hơn `services`.

Khi đặt tên, ưu tiên thuật ngữ xuất hiện trong invariant và runbook. Không dùng tên provider cho domain concept: domain dùng `Message`, không dùng `TelegramPost`.

### Function và side effect

Một function thuần như `chunk_messages()` dễ kiểm tra bằng input/output. Một operation side effect như `RunDigest.execute()` cần giữ thứ tự ở một nơi dễ đọc. Không chia nhỏ máy móc nếu việc tách che mất transaction order.

### Comment

Comment tốt:

```python
# Delivery precedes checkpoint so a crash may duplicate but cannot silently lose the batch.
```

Comment kém:

```python
# Commit the checkpoint.
```

Comment đầu giải thích quyết định và trade-off; comment sau lặp lại code.

### Error message

Error gửi cho operator phải nói boundary và điều kiện, không chứa secret/message. Exception cause giữ chi tiết cho debug nhưng CLI `_safe_error()` giới hạn output.

## 5. Học SOLID qua tình huống

### SRP: thêm format report

Sai: sửa `RunDigest` để nối Markdown. Đúng: thêm `ReportRenderer` adapter; `RunDigest` chỉ gọi `render()`.

### OCP: thêm analyzer

Sai: `if config.model_provider == ...` trong pipeline. Đúng: implementation `Analyzer` + registry key + config selector.

### LSP: thay publisher

Publisher mới phải chỉ trả success khi summary và document theo contract đã hoàn tất. Nếu nó bỏ attachment nhưng vẫn trả receipt, implementation không thay thế được Telegram publisher.

### ISP: tool export unread

Tool chỉ cần `UnreadMessageSource`; không nên phụ thuộc publisher/analyzer. Capability nhỏ làm test và quyền truy cập nhỏ hơn.

### DIP: test RunDigest

Test cung cấp fake port và clock, không patch sâu Telethon/Codex. Core phụ thuộc interface do core sở hữu.

## 6. Chọn design pattern đúng lúc

| Tình huống | Pattern nên cân nhắc | Không nên dùng khi |
| --- | --- | --- |
| thay provider/API | Adapter | chỉ là helper nội bộ |
| nhiều thuật toán cùng contract | Strategy | mới có một behavior không có nhu cầu thay |
| chọn implementation từ config | Registry + Factory | dynamic discovery không được kiểm soát |
| persistence có semantic riêng | Repository | chỉ bọc một biến local |
| retry/log/metrics cắt ngang | Decorator | decorator thay đổi business result |
| lifecycle có transition | State Machine | control flow one-shot đã rõ |
| dữ liệu có invariant | Value/Policy Object | object chỉ gom field vô nghĩa |
| dựng toàn object graph | Composition Root | construction bị rải ở caller |

Nguyên tắc YAGNI: đừng tạo framework plugin tổng quát. Hãy tạo extension point ở boundary đã có nhu cầu thay đổi thật.

## 7. Quy trình thay đổi chuẩn

### Bước 1: phân loại thay đổi

Xác định thay đổi thuộc một hoặc nhiều loại:

- data/config;
- domain contract;
- application behavior;
- adapter/provider;
- composition;
- runtime/deployment;
- state migration;
- operation/runbook.

### Bước 2: xác định owner và invariant

Viết một câu: “Owner là X; invariant không được phá là Y”. Nếu không viết được, chưa nên sửa.

### Bước 3: impact analysis

Tìm caller/config/test/docs phụ thuộc. Với public symbol hoặc thay đổi layer, dùng GitNexus upstream impact. Với config string/schema, dùng `rg` bổ sung vì reference động có thể không nằm trong graph.

### Bước 4: focused test

Viết hoặc chọn test tái hiện đúng behavior. Không cần chạy toàn suite trước khi có focused signal.

### Bước 5: sửa theo thứ tự dependency

Thông thường:

```text
domain/port contract
  → implementation
  → registry/composition
  → config/validation
  → caller/runtime/deployment
  → docs/runbook
```

Với config-only: config → validation/compile test → docs.

### Bước 6: verify theo rủi ro

- data/rule nhỏ: config + rule/pipeline focused test;
- adapter: contract test + focused integration;
- application invariant: application + acceptance;
- runtime/deployment/state: focused tests + architecture/operations gates;
- trước merge lớn: full `pytest` và quality gate.

### Bước 7: activation plan

Ghi rõ: deploy lúc nào, batch nào dùng behavior mới, probe/dry-run có cần không, checkpoint có thể đổi không, rollback bằng commit hay state backup.

## 8. Recipe: thêm hoặc sửa rule

### Mục tiêu

Thay policy mà không sửa orchestration hay provider code.

### File theo thứ tự

1. `config/profiles/<id>/rules.toml` (ví dụ `profiles/mti/rules.toml`): thêm/sửa `[[rules.entries]]`, catalog hoặc priority.
2. `tests/test_configuration.py`: type, unique ID, priority/catalog reference, numeric range.
3. test analyzer/pipeline/acceptance có fixture đại diện nếu semantic mới dễ bị LLM bỏ sót.
4. `docs/software-design-learning.md` nếu quy trình/loại criteria mới thay đổi cách mở rộng.

### Kiểm tra

- ID duy nhất, ổn định và không chứa ý nghĩa version tạm;
- `enabled` rõ ràng;
- priority tồn tại trong `rules.priorities`;
- criteria chỉ reference catalog tồn tại;
- description đủ cụ thể để prompt áp dụng nhưng không invent evidence;
- source evidence policy không bị hạ thấp.

### Test tối thiểu

```bash
uv run pytest tests/test_configuration.py tests/application/test_analysis_pipeline.py -q
```

### Activation

Deploy config; rule mới áp dụng từ batch triggered kế tiếp. Không cần reset checkpoint trừ khi có quyết định replay tin cũ.

## 9. Recipe: thêm catalog hoặc priority

1. Sửa `[rules.catalogs]` hoặc `[rules.priorities]`.
2. Cập nhật rule reference.
3. Kiểm tra loader freeze JSON-compatible data và priority rank.
4. Chạy configuration + renderer tests vì priority ảnh hưởng thứ tự report.

```bash
uv run pytest tests/test_configuration.py tests/contracts/test_report_renderer_contract.py tests/test_report.py -q
```

Không đưa danh sách catalog vào prompt hard-code; policy projection phải là nguồn duy nhất.

## 10. Recipe: đổi model Codex

Nếu chỉ đổi model cùng Codex CLI:

1. sửa `config/providers.toml` tại `providers.codex.model`;
2. chạy config test;
3. validate readiness bằng service context;
4. chạy recent sample hoặc dry-run có expected accounting;
5. deploy giữa hai batch.

Không cần tạo analyzer mới chỉ vì đổi model string. Cần analyzer mới khi invocation/auth/protocol/output mapping khác Codex CLI contract.

## 11. Recipe: thêm một LLM/analyzer provider

Hệ thống MBI sử dụng AI ở 2 vị trí độc lập:
- **Lõi phân tích ingestion theo lô/realtime** (`Analyzer` port trong Application Core).
- **Trợ lý biên tập báo cáo thủ công** (`ReportDraftingPort` trong UI).

### A. Thêm vào Pipeline phân tích tự động (Ingestion & Analysis Pipeline)

#### Contract phải giữ
Implementation phải đáp ứng `Analyzer.extract()` và `Analyzer.synthesize()`, trả domain `ChunkResult`/`AnalysisResult` đã qua accounting validation.

#### Thứ tự thực hiện (Ví dụ: tích hợp OpenCode / Local LLM)
1. **Adapter**: Nếu provider có transport JSON khác (ví dụ: OpenCode CLI / API), tạo `adapters/analysis/opencode.py` implement `AnalysisBackend` và tái dùng `AnalysisPipeline` (hoặc implement trực tiếp `Analyzer` nếu giao thức đặc thù).
2. **Typed Config**: Thêm dataclass cấu hình vào `configuration/models.py`:
   ```python
   @dataclass(frozen=True, slots=True)
   class OpencodeConfig:
       binary: str
       model: str
       timeout_seconds: int = 120
   ```
   Thêm field `opencode: OpencodeConfig | None = None` vào `ProvidersConfig`.
3. **Loader & Env allowlist**: Cập nhật `configuration/loader.py`, thêm biến môi trường allowlist (ví dụ: `OPENCODE_BIN`, `MBI_OPENCODE_BIN`), nạp bảng `[providers.opencode]`.
4. **Registry**: Đăng ký builder trong `composition/builtins.py`:
   ```python
   registry.analyzers.register("opencode", lambda config: OpencodeAnalyzer(config.providers.opencode))
   ```
5. **Kích hoạt Config**: Chọn `analyzer = "opencode"` trong `components.toml` và khai báo thông số trong `providers.toml` (hoặc cấu hình riêng của từng profile).
6. **Contract tests**: Thêm test kiểm thử mapping exact IDs, unknown rule, malformed output, timeout, redaction, retry.

### B. Thêm vào Trợ lý Soạn thảo Báo cáo (Report Generator UI)
1. Mở `ui/_lib/report_generator/ai_adapters.py`: Tạo `OpencodeDraftingAdapter` hiện thực `ReportDraftingPort` (`draft_vulnerability`, `draft_malware`).
2. Mở `ui/app_pages/generate_report.py`: Bổ sung lựa chọn engine vào dropdown `st.selectbox("AI Drafting Engine", [...])` và ánh xạ qua `_get_drafting_adapter`.

### Không được làm
- đọc API key trực tiếp trong `RunDigest`;
- bỏ dynamic exact-ID schema/validation;
- để provider tự chọn rule;
- truyền toàn environment cho subprocess;
- catch output lỗi rồi biến thành empty finding thành công.

### Test tối thiểu
```bash
uv run pytest tests/contracts/test_analyzer_contract.py tests/application/test_analysis_pipeline.py tests/composition -q
```

## 12. Recipe: thay đổi JSON contract LLM

Đây là thay đổi cross-boundary; phải cập nhật atomically:

1. base schema trong `mti_digest/schemas/`;
2. prompt tương ứng trong `mti_digest/prompts/`;
3. dynamic schema builder trong `CodexCliAnalyzer._schema()`;
4. normalizer `_normalize_extraction()`/`_normalize_synthesis()`;
5. parser/validator trong `application/stages.py`;
6. domain model nếu output đã validate có field mới;
7. renderer nếu field được hiển thị;
8. contract, pipeline, report và acceptance tests.

Kiểm tra ba lớp:

- schema-level: model buộc tạo shape đúng;
- normalization-level: shape transport chuyển đúng;
- semantic-level: exact IDs, known rules, evidence/count/source links.

```bash
uv run pytest tests/contracts/test_analyzer_contract.py tests/application/test_analysis_pipeline.py tests/test_codex.py tests/test_report.py -q
```

## 13. Recipe: thêm source provider

1. Xác định capability cần: batch, realtime, recent, unread.
2. Implement interface nhỏ nhất trong `adapters/source/<provider>.py`.
3. Map dữ liệu provider thành domain `Message`; normalize timezone/ID/URL.
4. Chuyển exception thành `SourceError` và redact dữ liệu nhạy cảm.
5. Thêm typed config + allowlisted secret nếu cần.
6. Đăng ký builder trong registry.
7. Chọn `components.source`.
8. Viết contract test cho `fetch_after`, ordering, duplicate ID, latest ID và read-only behavior.

Không làm thay đổi read/unread/source state như side effect của fetch. Nếu provider không có ID monotonic, phải thiết kế checkpoint semantic mới trước; không giả lập bằng timestamp tuỳ tiện.

## 14. Recipe: thêm publisher

1. Implement `ReportPublisher.publish(report, report_path) -> DeliveryReceipt`.
2. Xác định success chỉ khi tất cả payload bắt buộc đã được external system xác nhận.
3. Chuẩn hoá retryable/non-retryable error thành `DeliveryError`.
4. Redact credential và giới hạn response body trong error.
5. Thêm provider config/secret allowlist.
6. Register builder và chọn `components.publisher`.
7. Thêm contract test cho partial delivery, timeout, rate limit, receipt.
8. Thêm operation probe tương thích hoặc cập nhật `Application.probe()` nếu transport yêu cầu artifact khác.

Checkpoint ordering không đổi khi publisher đổi.

## 15. Recipe: thêm renderer hoặc report format

1. Implement `ReportRenderer` trong `adapters/report/`.
2. Chỉ dùng `AnalysisResult` và `ReportContext`; không fetch source hoặc đọc secret.
3. Bảo toàn source references, rules hash, run ID và processed/excluded counts.
4. Register renderer key.
5. Nếu extension/transport khác, cập nhật publisher contract và probe expectation.
6. Test deterministic ordering, escaping, truncation và filename.

Renderer là pure boundary càng nhiều càng tốt; persistence thuộc `ReportStore`.

## 16. Recipe: thêm report store

1. Implement `ReportStore.write()` trả path artifact đã bền vững.
2. Xác định retention/atomicity/permission.
3. Register `report_stores` builder.
4. Chọn `components.report_store`.
5. Contract test write failure và path trả về.

Không ghép upload/publish vào store; publisher là boundary riêng.

## 17. Recipe: thêm state store

State store phải cung cấp cả checkpoint và manifest repositories.

1. Implement `StateRepositories` trong adapter mới.
2. Giữ monotonic commit, explicit rebase, mutual exclusion và durability semantic.
3. Register `state_stores` builder.
4. Chọn `components.state_store`.
5. Chạy cùng contract suite với filesystem adapter.
6. Thiết kế migration và rollback trước khi production chuyển.

Database transaction có thể cải thiện atomicity nội bộ nhưng không tạo exactly-once với Telegram; delivery ordering vẫn giữ.

## 18. Recipe: thêm pipeline stage

Pipeline stage là thay đổi contract, không phải chỉ thêm tên vào config.

1. Viết input/output type và responsibility của stage.
2. Đặt pure logic trong `application/stages.py` hoặc class stage trong application.
3. Chèn vào `PipelineConfiguration.stage_order` ở vị trí có lý do.
4. Dùng `ArtifactNamespaces.stage()` để tránh ghi đè artifact.
5. Cập nhật `AnalysisPipeline` wiring.
6. Cập nhật schema/prompt nếu stage đổi payload LLM.
7. Test output, failure, ordering và accounting invariant.
8. Cập nhật sơ đồ pipeline trong architecture.

Không cho phép config tuỳ ý sắp xếp stage nếu các stage có precondition cứng. Hiện pipeline cố định có chủ ý và constructor reject order khác.

## 19. Recipe: thêm config field hoặc responsibility include

### Thêm field vào responsibility có sẵn

1. thêm field typed vào frozen dataclass;
2. thêm key vào `_unknown()` allowset đúng table;
3. parse bằng helper strict và validate range/cross-field;
4. thêm field vào TOML owner;
5. truyền field tới consumer qua config object;
6. test missing/wrong type/boundary/unknown key;
7. cập nhật control/architecture/runbook nếu operator thấy field.

### Thêm responsibility mới

1. thêm table/file TOML có đúng một top-level table;
2. thêm responsibility vào loader allowset và `ProductionConfig`;
3. thêm include vào `production.toml`;
4. cập nhật hash/config tests;
5. cập nhật tree và source-of-truth table trong docs.

Không dùng fallback im lặng cho field production bắt buộc. Migration có thể có default tạm nhưng phải có removal plan rõ.

## 20. Recipe: đổi lịch hoặc interval

1. sửa `config/service.toml`;
2. validate cross-field: positive interval, valid time range, active days/timezone;
3. compile deployment vào thư mục rỗng;
4. đọc toàn bộ `OnCalendar` output, đếm mốc đầu/cuối;
5. chạy deployment compiler tests;
6. cập nhật README/control/runbook nếu đây là production schedule mới;
7. deploy khi service inactive;
8. xác nhận next trigger sau deploy.

```bash
uv run pytest tests/test_configuration.py tests/deployment/test_systemd_compiler.py tests/test_cli.py -q
```

Schedule mới có hiệu lực ở timer plan sau deploy; batch đang chạy không hot-reload.

## 21. Recipe: thêm dispatch policy

Chỉ dùng cho realtime capability.

1. implement `DispatchPolicy` với `flush_interval`, `accept`, `flush`, `discard_through`;
2. định nghĩa ordering, dedup và shutdown flush semantic;
3. register key trong `dispatch_policies`;
4. mở rộng config literal/validation;
5. test concurrency, flush rỗng, duplicate và discard-through;
6. test runtime shutdown/reconnect;
7. cập nhật control doc nếu policy được phép chọn production.

Policy không tự publish hoặc commit checkpoint; nó chỉ quyết định message nào được release cho `RunDigest`.

## 22. Recipe: thêm runtime mode

Đây là thay đổi lớn vì chạm lifecycle và deployment topology.

1. định nghĩa semantic mode và state transitions;
2. implement `RuntimeStrategy` trong `runtime/`;
3. tái dùng `RunDigest` thay vì copy transaction;
4. mở rộng `RuntimeMode` và loader validation;
5. nối operation trong `Application`/CLI;
6. thêm branch pure trong `SystemdCompiler`;
7. đưa mọi unit mode cũ/mới vào managed set để switch sạch;
8. test strategy, compiler plan, deploy rollback và graceful stop;
9. cập nhật architecture, control và runbook;
10. dry-run/staging rồi mới chuyển production.

Không triển khai mode mới bằng shell loop hoặc cron riêng ngoài compiler; như vậy sẽ tạo hai nguồn kích hoạt.

## 23. Recipe: thêm CLI command

1. xác định operation có nghĩa ở `Application` hoặc maintenance service; CLI không chứa business logic;
2. thêm method vào `ApplicationOperations` Protocol nếu cần injection test;
3. thêm subparser/argument;
4. route command tới operation;
5. map exception vào taxonomy/exit code hiện có hoặc thiết kế category mới;
6. test parse, success output, safe error và side effect;
7. cập nhật command matrix trong control doc và runbook nếu operator dùng.

Output mặc định ngắn, không in secret/message. Machine-readable output chỉ thêm khi có consumer thật.

## 24. Recipe: thay đổi systemd/deployment

1. sửa `DeploymentPaths` hoặc `SystemdCompiler`, không sửa unit active;
2. đảm bảo compiler deterministic;
3. cập nhật `MANAGED_UNITS`, desired/enable/start plan;
4. test content hardening, calendar và topology;
5. test deploy transaction/rollback;
6. compile vào thư mục rỗng và chạy `systemd-analyze verify` trên Linux;
7. cập nhật control/runbook;
8. deploy và xác nhận systemctl.

Các directive bảo vệ mặc định (`User`, `Group`, `UMask`, `NoNewPrivileges`, `ProtectSystem`, `ProtectHome`, timeout, read-write path) không được bỏ nếu không có threat/risk review.

## 25. Recipe: thêm retry, logging hoặc metrics

Ưu tiên Decorator quanh port/backend:

1. xác định operation nào retryable và idempotency ra sao;
2. decorator giữ nguyên input/output/exception contract;
3. retry có max attempts/backoff rõ;
4. log/metric không chứa secret/message;
5. register/wrap tại composition boundary;
6. test số lần gọi, terminal error và cancellation.

Không retry toàn `RunDigest` bên trong process sau partial delivery. Retry transport phải biết receipt/partial state; systemd retry batch có thể tạo duplicate theo at-least-once.

## 26. Recipe: thay đổi state schema

1. mô tả old/new schema và invariant;
2. viết reader tương thích hoặc migration command idempotent;
3. tạo backup trước migration;
4. dùng same-directory atomic replace/transaction;
5. validate migrated state trước activation;
6. có rollback về archive cụ thể;
7. test crash ở từng boundary quan trọng;
8. cập nhật status/runbook.

Không migration ngầm trong getter nếu nó có thể thay đổi state mà operator không biết.

## 27. Recipe: thêm provider secret

1. thêm placeholder `${MTI_*}` trong đúng provider table;
2. thêm exact path → variable mapping vào `_ENV_ALLOWLIST`;
3. thêm typed validation và không log value;
4. cập nhật `/etc/mti-digest/mti-digest.env` qua vận hành, owner root/group service/mode 0640;
5. thêm redaction nếu secret có thể xuất hiện trong stderr/response;
6. validate bằng service account;
7. cập nhật runbook rotation.

Không cho interpolation ở path tuỳ ý và không truyền toàn environment cho child process.

## 28. Recipe: đổi retention

1. sửa `config/retention.toml`;
2. kiểm tra positive days;
3. test prune chỉ xóa report thuộc phạm vi adapter, không xóa `.runs`, state hoặc file ngoài directory;
4. xem dung lượng hiện tại;
5. deploy từ batch kế tiếp.

Retention là policy artifact, không áp dụng cho checkpoint/manifest nếu chưa có thiết kế audit retention riêng.

## 29. Recipe: đổi Telegram destination

1. rotate `MTI_DESTINATION_CHAT` trong env file; không commit ID;
2. xác nhận type integer và bot có quyền;
3. chạy `deploy.sh check`;
4. chạy `probe-delivery` và xác nhận summary + attachment ở destination mới;
5. xác nhận checkpoint không đổi;
6. start/giữ timer cho batch kế tiếp.

Không dùng batch thật làm probe đầu tiên.

## 30. Recipe: thêm artifact stage

1. đặt artifact dưới `reports/.runs/<run_id>/<stage>/<item>` qua `ArtifactNamespaces`;
2. không ghi đè input/rules/schema/result của stage khác;
3. permission 0700 directory/0600 file nếu chứa evidence;
4. không đưa secret vào artifact;
5. xác định retention/diagnostic owner;
6. test path traversal và deterministic naming.

## 30b. Recipe: thêm một kênh giám sát mới (Profile Abstraction & Multi-Channel)

Hệ thống MBI cho phép thêm kênh giám sát mới (ví dụ: `mti-x`, `fsi`, `cloud`) mà **không cần sửa mã nguồn**, tuân thủ nguyên tắc Open/Closed Principle.

### Cách 1: Thao tác tự động qua UI (Khuyến nghị)
1. Truy cập trang **Channel Profiles** trên MBI Admin Console.
2. Mở tab **➕ Thêm Channel Profile mới**.
3. Khai báo: `Profile ID` (ví dụ `mti-x`), `Profile Name`, `Domain`, Telegram source channel & destination chat, và chọn Profile mẫu (template) kế thừa (`mti` hoặc `sni`).
4. Nhấn **Tạo Profile mới**: Hệ thống tự động tạo cây thư mục `config/profiles/<id>/` và cập nhật `config/channel_profiles.json`.

### Cách 2: Khai báo qua GitOps (Configuration-driven)
1. **Tạo thư mục cấu hình**: Tạo `config/profiles/<new_id>/` và `config/profiles/<new_id>/prompts/`.
2. **Cấu hình độc lập**:
   - `runtime.toml`: Khai báo state/work/report directory riêng:
     ```toml
     [runtime]
     state_directory = "/var/lib/mti-digest/<new_id>"
     work_directory = "/var/lib/mti-digest/<new_id>/work"
     report_directory = "/var/lib/mti-digest/<new_id>/reports"
     ```
   - `providers.toml`: Khai báo nguồn đọc Telegram, nhóm chat đích và LLM model/binary cho kênh.
   - `rules.toml`: Định nghĩa danh mục quy tắc, trọng số ưu tiên và từ khóa domain riêng.
   - `prompts/extract.md` & `prompts/synthesize.md`: System prompts chuyên biệt.
   - `production.toml`: Entrypoint include các file cấu hình.
3. **Đăng ký danh mục**: Thêm entry vào `config/channel_profiles.json`.

### Vận hành và kiểm tra kênh mới
1. Validate cấu hình: `python -m mti_digest validate --profile <new_id>`
2. Khởi tạo checkpoint ban đầu: `python -m mti_digest bootstrap --profile <new_id>`
3. Chạy thử dry-run: `python -m mti_digest run --profile <new_id> --dry-run`
4. Quản trị qua UI: Tất cả trang (**Overview**, **Operations**, **Rules**, **Generate Report**, **Prompts**, **Incidents**) tự động hiển thị kênh mới.
5. Kích hoạt định kỳ: Compile deployment unit riêng qua `python -m mti_digest compile-deployment --output-dir /etc/systemd/system/ --unit-prefix mti-digest-<new_id>`.

## 30c. Recipe: Kiến trúc Fullstack Decoupled (Starlette ASGI API + React SPA)

Để giải quyết triệt để vấn đề mất trạng thái của Streamlit (vốn rerun toàn bộ script khi chuyển tab hoặc reload trang khiến các tiến trình vận hành dài bị gián đoạn hoặc mất dấu log), MBI chuyển sang kiến trúc **Decoupled SPA + Async API**:

### 1. Kiến trúc tổng thể
- **Backend API (`mbi_api/`)**: Dựng trên `Starlette` và `uvicorn` siêu nhẹ (<30MB RAM trên Snapdragon 625 `qcom-msm8953`), cung cấp REST API cho toàn bộ chức năng quản trị:
  - `/api/operations`: Quản lý danh mục operation và kích hoạt chạy nền out-of-band.
  - `/api/profiles`: Quản lý channel profiles (liệt kê, thêm mới, sửa, xóa profile).
  - `/api/telemetry`: Thu thập checkpoint offset, rule counts, database size, channel health.
  - `/api/incidents`: Tra cứu incident registry, filter theo severity, CVE, từ khóa và render Telegram link trực tiếp.
  - `/api/rules`: Đọc/ghi catalog rules (bật/tắt rule tức thời, sửa raw TOML).
  - `/api/reports`: Cào bài viết web, gọi AI LLM draft báo cáo kỹ thuật và render file `.docx` trả về client.
  - `/api/config`: Duyệt cây cấu hình và chỉnh sửa file cấu hình production/profile.
  - `/api/docs`: Đọc tài liệu hệ thống dạng Markdown trực tiếp trong console.
- **Persistent Job Store (`mbi_api/job_store.py`)**:
  - Lưu trữ trạng thái tiến trình độc lập vào `jobs.sqlite` (`/var/lib/mti-digest/jobs.sqlite` hoặc local `.state/jobs.sqlite`), tách biệt hoàn toàn khỏi `mti-state.sqlite`.
  - Thực thi qua Thread Pool nền (`ThreadPoolExecutor`). Khi operator bấm chạy lệnh, đóng tab, reload trang hoặc mất kết nối mạng, tiến trình vẫn chạy bình thường trên server. Khi mở lại, trạng thái và toàn bộ stdout/stderr logs vẫn được bảo toàn nguyên vẹn.
- **Frontend SPA (`ui/frontend/`)**:
  - React 18 + TypeScript + Vite + TailwindCSS + Lucide Icons.
  - Tối ưu cho thiết bị nhúng: Biên dịch thành bundle tĩnh nhẹ (~250KB uncompressed, ~70KB gzipped) tại `ui/frontend/dist/`.
  - Server Starlette phục vụ trực tiếp `ui/frontend/dist/` qua `StaticFiles` với fallback về `index.html` cho client routing. Thiết bị production (Snapdragon 625) **không cần cài đặt Node.js hay NPM**, chỉ cần Python runtime chạy `uvicorn`.

### 2. Cách thêm một Operation mới vào hệ thống
1. Mở `mbi_api/routes/operations.py`.
2. Khai báo thêm spec trong `OPERATION_SPECS`:
   ```python
   OperationSpec(
       id="custom-action",
       name="Tên hành động",
       description="Mô tả công việc thực hiện",
       area="Runtime / Maintenance / ...",
       risk="safe" | "destructive",
       command_template=["python", "-m", "mti_digest", "custom-subcommand", "--profile", "{profile_id}"],
   )
   ```
3. Frontend tại trang **Operations** sẽ tự động nhận diện spec mới, hiển thị badge phân loại rủi ro (safe/destructive) và yêu cầu xác thực rủi ro trước khi bấm chạy.

### 3. Quy trình phát triển và kiểm thử UI/API
1. **Chạy dev backend**: `uv run uvicorn mbi_api.app:app --host 0.0.0.0 --port 8501 --reload`
2. **Chạy dev frontend (HMR)**:
   ```bash
   cd ui/frontend
   npm run dev  # Vite dev server chạy tại port 5173 và proxy request /api sang port 8501
   ```
3. **Biên dịch SPA trước khi commit**:
   ```bash
   cd ui/frontend
   npm run build  # Sinh bundle vào ui/frontend/dist/
   ```
4. **Kiểm thử API tự động**:
   - `uv run pytest tests/api -q`: Chạy bộ 12 integration tests sử dụng in-process `AsgiClient` không phụ thuộc thư viện HTTP ngoài.

## 31. Ma trận test vừa đủ

| Loại thay đổi | Focused test bắt buộc | Gate bổ sung khi rủi ro cao |
| --- | --- | --- |
| rule/catalog/config value | configuration + affected pipeline/report | dry-run/sample |
| domain type/invariant | domain + application | acceptance + mypy |
| port | public contract + all implementations | architecture |
| adapter | adapter contract + error cases | focused integration |
| composition/registry | composition tests | config validate |
| LLM schema/prompt | analyzer contract + pipeline | sample/dry-run |
| runtime/dispatch | runtime tests | deployment/acceptance |
| compiler/systemd | deployment + operations | systemd-analyze verify |
| state | repository contract + crash/lock cases | backup/restore rehearsal |
| docs only | docs traceability + link/stale scan | không cần full suite nếu không chạm code |

Full gate trước merge thay đổi kiến trúc hoặc production-critical:

```bash
uv run pytest -q
uv run python scripts/validate_quality.py
git diff --check
```

Test không thay thế production verification; probe, timer status, manifest và receipt vẫn cần khi boundary bên ngoài thay đổi.

## 32. Checklist Definition of Done

- [ ] Owner/layer đúng và dependency không import ngược.
- [ ] Invariant liên quan được nêu và có test bảo vệ.
- [ ] Config strict, không key/secret fallback mơ hồ.
- [ ] Implementation mới qua port/registry nếu là boundary thay thế được.
- [ ] Error map đúng category và không lộ secret.
- [ ] State/delivery ordering không đổi ngoài ý muốn.
- [ ] Focused test pass; full gate chạy theo mức rủi ro.
- [ ] Deployment plan/activation timing rõ.
- [ ] Handbook owner được cập nhật, không tạo tài liệu trùng.
- [ ] Rollback có commit hoặc backup cụ thể.

## 33. Bài tập cho intern

### Bài 1: trace một batch

Từ CLI `run`, ghi lại symbol/path cho tới `checkpoint.commit()`. Xác định nơi có thể phát sinh từng exit category.

### Bài 2: thêm rule tắt mặc định

Thêm rule test-only vào fixture config, chứng minh loader nhận rule, analyzer projection chỉ gồm rule enabled và production config không đổi.

### Bài 3: fake publisher

Viết fake publisher trả receipt và fake publisher lỗi sau summary. Dùng test `RunDigest` chứng minh checkpoint chỉ tiến trong trường hợp delivery contract hoàn tất.

### Bài 4: component mới

Tạo renderer đơn giản trong test, đăng ký vào registry cục bộ, build application và chứng minh không sửa global registry.

### Bài 5: schedule

Compile một config triggered 30 phút trong khung nhỏ, đếm calendar và giải thích vì sao end được tính. Không deploy.

Hoàn thành năm bài và giải thích được trade-off quan trọng hơn việc chỉ làm test pass.

## 35. Bài học incident shadow/enforce ở mức tài liệu

Incident registry là ví dụ rollout state rồi mới đổi projection: Task 3 kích hoạt SQLite,
Task 4 cố định transaction ordering (render/store report trước, rồi một transaction stage
run state, incident mutations, outbox item và checkpoint, delivery chỉ qua drain outbox),
Task 7 giữ shadow projection byte-equivalent, Task 9 đặt enforce sau `incidents.mode`.

Trust boundary cần nhớ: Codex chỉ trích xuất `ObservationFeatures` có evidence, không cấp
`incident_id` và không quyết định suppression; `IncidentResolver` của application là nơi
duy nhất quyết định identity/material delta; mọi uncertainty hoặc resolver failure phải
fail-open để không mất message. Khi review thay đổi incident, kiểm tra đúng ba nơi này
trước khi nhìn report Markdown: domain policy typed, resolver thuần và adapter SQLite.

## 34. Từ điển thuật ngữ

| Thuật ngữ | Nghĩa trong MTI |
| --- | --- |
| Account | phân loại mỗi input message đúng một lần |
| Adapter | implementation chuyển external API/format thành port |
| Batch | tập message được xử lý trong một `RunDigest` |
| Bundle hash | hash nội dung config/rule không chứa secret |
| Checkpoint | source ID đã hoàn tất theo delivery policy |
| Composition root | nơi duy nhất dựng concrete object graph |
| Contract | semantic mà implementation thay thế phải giữ |
| Dispatch policy | cách release message realtime thành batch |
| Manifest | audit record có cấu trúc của một run |
| Port | interface capability do application sở hữu |
| Probe | kiểm tra delivery không đọc source/commit state |
| Rebase | di chuyển checkpoint có chủ đích, có thể replay |
| Runtime mode | lifecycle triggered hoặc realtime |
| Strategy | implementation thuật toán/lifecycle có thể chọn |
