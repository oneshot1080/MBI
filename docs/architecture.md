# Kiến trúc hệ thống MTI Security Digest

> **MBI (MB Intelligence) Multi-Channel Platform**: Nền tảng thu thập và phân tích tin tức đa luồng thông minh. Hệ thống tích hợp sẵn các domain profile chuyên biệt: **MTI** (Cybersecurity & Threat Intelligence) và **SNI** (Service Quality & CSKH), đồng thời cho phép mở rộng không giới hạn các kênh giám sát mới (`mti-x`, v.v.).

Tài liệu này mô tả kiến trúc đang tồn tại trong source tại commit hiện hành. Nó phân biệt rõ **capability được code hỗ trợ** với **mode production đang active**: hệ thống hỗ trợ `triggered` và `realtime`, còn production hiện dùng `triggered`.

## 1. Bối cảnh và trách nhiệm hệ thống

MBI giải quyết bài toán giám sát thông tin đa kênh với yêu cầu kiểm toán và độ tin cậy cao:

```text
Telegram source channels (MTI source / SNI source / etc.)
        │ message, metadata, source URL
        ▼
MBI Multi-Channel Intelligence Engine (Profiles: MTI, SNI, ...)
        │ validated findings + summary + Markdown report
        ▼
Telegram destination chats (MTI alert / SNI alert / etc.)
```

Hệ thống chịu trách nhiệm:

- đọc message mới sau checkpoint mà không làm thay đổi source;
- áp dụng rule và catalog đã version hoá theo từng channel profile độc lập;
- buộc LLM account đủ từng message ID;
- tạo report và evidence có thể truy ngược;
- gửi summary và document tới đúng đích của từng profile;
- commit checkpoint theo đúng thứ tự an toàn, cô lập trạng thái theo từng kênh;
- tạo manifest cho mọi trạng thái quan trọng;
- biên dịch config runtime thành deployment plan systemd.

Hệ thống không chịu trách nhiệm:

- crawl web hoặc xác minh tin ngoài evidence được cung cấp;
- tự thay đổi rule từ nội dung message;
- bảo đảm exactly-once qua ranh giới Telegram và filesystem;
- quản trị user/channel Telegram;
- tự hot-reload config trong một process đang chạy.

## 2. Phong cách kiến trúc

Đây là **modular monolith theo hexagonal architecture**:

- `domain` chứa ngôn ngữ nghiệp vụ trung lập với provider;
- `application` chứa use case và port do core sở hữu;
- `adapters` chuyển API/format bên ngoài sang port;
- `composition` là nơi duy nhất chọn và nối implementation;
- `runtime` điều phối lifecycle theo mode;
- `configuration` biến bundle TOML thành object graph bất biến;
- `deployment` biến cùng config đó thành unit systemd.

Hướng phụ thuộc bắt buộc:

```text
domain
  ▲
  │
application ◄──────── runtime
  ▲                    ▲
  │                    │
adapters          composition ─────► configuration
  ▲                    │                  ▲
  └────────────────────┴──────────────────┘
                       ▲
                       │
                      CLI

deployment ──► configuration + deployment models
```

Ý nghĩa của mũi tên: module ở đầu mũi tên có thể được import; core không quay ngược để import adapter. `composition` được phép biết cả port và implementation vì đây là composition root.

## 3. Cây thư mục và quyền sở hữu

```text
MTI/
├── README.md
├── config/
│   ├── channel_profiles.json    danh mục các channel profiles (mti, sni, ...)
│   ├── profiles/                cấu hình và prompts tách biệt theo từng channel profile
│   │   ├── mti/                 kênh Cybersecurity: rules, providers, runtime, prompts
│   │   └── sni/                 kênh Service Quality: rules, providers, runtime, prompts
│   ├── production.toml          entrypoint và thứ tự include mặc định
│   ├── service.toml             mode, timezone, active days, lịch
│   ├── runtime.toml             state/work/report directories
│   ├── components.toml          tên implementation được chọn
│   ├── pipeline.toml            giới hạn chunk
│   ├── providers.toml           Telegram/Codex, secret placeholder
│   ├── mti_digest_rules.toml    priorities, catalogs, rule entries
│   ├── resilience.toml          timeout và retry
│   ├── retention.toml           thời gian giữ report
│   ├── incidents.toml           incident registry & deduplication config
│   └── schema.json              contract của entrypoint config v2
├── mti_digest/
│   ├── domain/
│   │   └── models.py            Message, Checkpoint, Finding, Manifest...
│   ├── application/
│   │   ├── ports.py             capability Protocol do core định nghĩa
│   │   ├── run_digest.py        use case batch và delivery invariant
│   │   ├── analysis_pipeline.py chuỗi stage typed
│   │   └── stages.py            chunking và validation thuần
│   ├── configuration/
│   │   ├── models.py            immutable typed production config
│   │   ├── loader.py            load/merge/interpolate/validate/hash
│   │   └── validation.py        lỗi schema và value
│   ├── composition/
│   │   ├── registry.py          registry và builder Protocol
│   │   ├── builtins.py          đăng ký implementation mặc định
│   │   └── application.py       Application, Factory, build_application
│   ├── adapters/
│   │   ├── source/telegram.py   Telegram source và listener
│   │   ├── analysis/codex.py    Codex transport, retry, normalization
│   │   ├── publishing/telegram.py Telegram Bot API publisher
│   │   ├── report/markdown.py   AnalysisResult → RenderedReport
│   │   ├── report/filesystem.py ghi/prune report
│   │   └── state/               checkpoint, manifest, atomic write, lock
│   ├── runtime/
│   │   ├── triggered.py         one-shot strategy
│   │   ├── realtime.py          catch-up/listen/flush/reconnect
│   │   ├── dispatch.py          immediate và micro-batch policy
│   │   ├── state_machine.py     transition lifecycle realtime
│   │   └── contracts.py         RuntimeStrategy Protocol
│   ├── deployment/
│   │   ├── models.py            DeploymentPlan và SystemdUnit
│   │   └── systemd_compiler.py  pure config → unit/enable/start plan
│   ├── prompts/                 instruction cố định cho Codex
│   ├── schemas/                 JSON Schema cho extract/synthesize
│   ├── cli.py                   command routing và exit taxonomy
│   ├── errors.py                lỗi ổn định theo boundary
│   └── __main__.py              python -m mti_digest
├── ui/                          Streamlit admin console và read models
├── scripts/                     maintenance use cases có chủ đích
├── systemd/                     artefact tham chiếu, không phải nguồn chân lý
├── tests/
│   ├── domain/                  value semantics
│   ├── application/             use case và pipeline
│   ├── contracts/               adapter tuân thủ port
│   ├── composition/             registry và object graph
│   ├── runtime/                 strategy/policy/state machine
│   ├── deployment/              compiler và plan
│   ├── architecture/            dependency/public contract gates
│   └── docs/                    handbook traceability
├── docs/                        handbook active
└── deploy.sh                    transactional deployment
```

Một file mới phải được đặt theo **trách nhiệm sở hữu**, không theo nơi caller tình cờ dùng nó. Ví dụ: JSON output validation thuộc application pipeline, còn subprocess Codex thuộc adapter.

Các path cần nhớ khi điều hướng hoặc truy vấn GitNexus:

| Path | Trách nhiệm |
| --- | --- |
| `config/service.toml` | mode và schedule |
| `config/runtime.toml` | path state/work/report |
| `config/components.toml` | component selector |
| `config/pipeline.toml` | giới hạn chunk |
| `config/providers.toml` | provider/model/secret placeholder |
| `config/profiles/mti/rules.toml` | rule, catalog và priority theo profile |
| `config/resilience.toml` | timeout/retry |
| `config/retention.toml` | retention policy |
| `mti_digest/domain/` | provider-neutral model |
| `mti_digest/application/` | port và use case |
| `mti_digest/configuration/` | typed config boundary |
| `mti_digest/composition/` | object graph owner |
| `mti_digest/adapters/` | external implementation |
| `mti_digest/runtime/` | lifecycle strategy |
| `mti_digest/deployment/` | deployment compiler |
| `mti_digest/prompts/` | trusted LLM instruction |
| `mti_digest/schemas/` | structured-output contract |
| `mti_digest/cli.py` | operational command adapter |
| `mti_digest/errors.py` | shared error taxonomy |
| `ui/` | Admin console, trang vận hành, tài liệu contextual |
| `systemd/mti-admin.service` | Unit service tĩnh cho admin console trên Tailscale |
| `systemd/mti-admin.sudoers` | Chính sách sudoers least-privilege cho mti-admin |

## 3.1. Kiến trúc Trừu tượng hoá Profile (Profile Abstraction & Channel Isolation)

MBI tổ chức các kênh nghiệp vụ theo mô hình **Profile-First**:
- **Cấu trúc thư mục độc lập**: Mỗi kênh sở hữu một package con dưới `config/profiles/<id>/`:
  - `production.toml`: Kế thừa các chính sách hạ tầng toàn cục (`service.toml`, `components.toml`, `pipeline.toml`, `resilience.toml`, `retention.toml`, `incidents.toml`), đồng thời include các thành phần chuyên biệt của profile.
  - `rules.toml`: Chứa bộ danh mục thực thể, từ khóa và thang điểm ưu tiên của kênh (ví dụ: MTI tập trung CVE/Malware, SNI tập trung gián đoạn dịch vụ/CSKH).
  - `providers.toml`: Nguồn đọc Telegram, nhóm đích Telegram, và LLM runner riêng cho profile.
  - `runtime.toml`: Phân vùng thư mục lưu trữ độc lập tại `/var/lib/mti-digest/<id>/`.
  - `prompts/extract.md` & `prompts/synthesize.md`: System prompt hướng dẫn LLM trích xuất và tổng hợp theo nghiệp vụ kênh.
- **Cô lập trạng thái (State & Incident Isolation)**:
  - Mỗi profile sở hữu database SQLite riêng biệt (`mti-state.sqlite`), lưu trữ độc lập Checkpoint, Run Manifests, và Incident Registry.
  - Quá trình rebase, replay hoặc checkpoint reset của kênh này tuyệt đối không ảnh hưởng đến vị trí đọc hay lịch sử của kênh khác.
- **Tương thích CLI và Web Console**:
  - Module `mti_digest.composition.application` cung cấp `build_profile_application(profile_id, environ)` để khởi tạo Application graph theo đúng profile.
  - Tất cả script bảo trì (`check_production_readiness.py`, `export_unread_mti.py`, `analyze_recent_mti.py`, `rebase_recent_mti.py`, `reset_checkpoint_to_latest.py`) đều nhận cờ `--profile` (`-p`).
  - Giao diện Admin Console cung cấp bộ chuyển đổi kênh (Channel Selector) và trình quản lý Channel Profiles trực quan.

## 4. Domain model

`mti_digest/domain/models.py` định nghĩa các giá trị bất biến bằng frozen dataclass:

| Nhóm | Kiểu chính | Vai trò |
| --- | --- | --- |
| Input | `Message`, `Checkpoint` | Message trung lập provider và vị trí nguồn đã commit |
| Policy | `AnalysisRule`, `AnalysisPolicy`, `BatchWindow` | Rule projection và giới hạn xử lý |
| Analysis | `ChunkResult`, `Finding`, `DuplicateGroup`, `AnalysisResult` | Kết quả đã qua validation |
| Report | `ReportContext`, `RenderedReport` | Metadata tin cậy và artifact sẵn sàng gửi |
| Audit | `RunManifest`, `RunOutcome`, `DeliveryReceipt` | Trạng thái durable và xác nhận bên ngoài |

Domain không chứa Telegram client, aiohttp session, filesystem path production hay subprocess Codex. Một adapter có thể thay đổi mà không đổi ý nghĩa của `Message`, `Finding` hoặc `Checkpoint`.

## 5. Port và capability

`application/ports.py` chia interface theo capability nhỏ:

- `MessageSource`: fetch sau checkpoint và lấy latest ID;
- `RealtimeMessageSource`: thêm listener có thể đóng;
- `RecentMessageSource`, `UnreadMessageSource`: capability bảo trì riêng;
- `CheckpointStore`: load/bootstrap/commit;
- `RunManifestStore`: ghi audit manifest;
- `RunLock`: mutual exclusion;
- `Analyzer`: extract và synthesize typed result;
- `ReportRenderer`: domain result → transport-neutral report;
- `ReportStore`: persist report;
- `ReportPublisher`: gửi report và trả receipt.

`MaintenanceMessageSource` hợp nhất capability production cần, nhưng use case cụ thể vẫn type theo interface nhỏ nhất có thể. Đây là cách tránh một interface “provider service” khổng lồ.

## 6. Composition root và object graph

`build_application()` thực hiện đúng ba việc:

1. `load_production_config()` tạo `ProductionConfig` bất biến;
2. `create_builtin_registry()` tạo registry cục bộ, không dùng mutable global;
3. `ApplicationFactory.create()` resolve tên component từ config và dựng `Application`.

Object graph mặc định:

```text
Application
├── TelegramMessageSource
├── CodexAnalysisAdapter
│   └── AnalysisPipeline
│       └── RetryingAnalysisBackend
│           └── CodexCliAnalyzer
├── MarkdownReportAdapter
├── FilesystemRepositories
│   ├── FilesystemCheckpointRepository
│   └── FilesystemRunManifestRepository
├── publisher builder ──► TelegramReportPublisher per HTTP session
├── report-store builder ──► FilesystemReportAdapter per report directory
└── dispatch-policy builder
    ├── ImmediateDispatchPolicy
    └── MicroBatchDispatchPolicy
```

Publisher được build theo HTTP session của mỗi operation để không giữ session sống ngoài lifecycle. Registry được tạo cho từng application nên test hoặc deployment khác có thể thêm builder mà không làm bẩn process global.

## 7. Bundle cấu hình

`config/production.toml` chỉ chứa `config_version = 2` và danh sách include. Mỗi include phải:

- nằm bên trong thư mục config;
- chứa đúng một responsibility table;
- không lặp responsibility;
- không có key lạ;
- có type và constraint hợp lệ.

Loader merge tám responsibility: `service`, `runtime`, `components`, `pipeline`, `providers`, `rules`, `resilience`, `retention`. Secret chỉ được interpolate ở path nằm trong allowlist và phải dùng đúng biến môi trường đã quy định. Cách này ngăn một placeholder tuỳ ý đọc environment ngoài ý muốn.

Kết quả là `ProductionConfig` frozen. `bundle_hash` được tính từ nội dung root và include chưa chứa secret; hash này đi vào analysis policy, run ID, report context và manifest để một kết quả có thể gắn với đúng phiên bản rule/config.

Chi tiết hiệu lực config nằm trong [cơ chế kiểm soát và kích hoạt](control-and-activation.md).

## 8. Luồng batch `triggered` đang active

Production hiện compile thành:

```text
mti-digest.timer
  └── OnCalendar: Mon..Fri, 07:00 ... 18:00, mỗi 60 phút
      └── mti-digest.service (oneshot)
          └── python -m mti_digest run --config .../production.toml
```

CLI dựng một `Application`, rồi `Application.run()` tạo HTTP session, `RunDigestRequest` và `RunDigestDependencies`. `RunDigest.execute()` sở hữu transaction logic ở cấp ứng dụng:

```text
acquire run.lock
  → load checkpoint
  → write started manifest
  → source.fetch_after(checkpoint)
  → no messages? write no_new_messages và kết thúc
  → analyze chunks
  → write analyzed manifest
  → render + persist report
  → write rendered manifest
  → dry-run? write dry_run và kết thúc
  → publisher.publish(summary + document)
  → write delivered manifest
  → checkpoint.commit(last message ID)
  → write committed manifest
  → release lock
```

Run ID là hash của `rules_hash` và canonical message JSON. Cùng message set và cùng policy tạo cùng ID, giúp truy vết/replay có tính quyết định.

## 9. Pipeline phân tích

Pipeline logic nằm ngoài Codex transport:

```text
sanitize-project
  → chunk
  → extract từng chunk
  → accounting-validation
  → synthesize
  → final-validation
```

### Sanitize và chunk

- loại ký tự NUL khỏi text;
- giữ ID, timestamp, URL và metadata nguồn;
- chia theo cả `messages_per_batch` và `max_characters`;
- ghi namespace artifact riêng cho từng stage/chunk.

### Extract

Mỗi chunk được gửi cùng projection rule tin cậy. Codex chạy:

- `--ephemeral`;
- `--ignore-user-config` và `--ignore-rules`;
- sandbox `read-only`;
- output schema được tạo động theo đúng tập message ID;
- environment con chỉ nhận allowlist tối thiểu.

Schema động dùng object key theo từng message ID. Normalizer chuyển object về cấu trúc application hiểu được. Đây là cơ chế khắc phục output thiếu ID hoặc array rỗng: schema bắt model tạo đúng key, validator vẫn kiểm tra lại.

### Accounting validation

Validator bắt buộc:

- tập ID output bằng chính xác tập ID input;
- mỗi ID chỉ có một disposition;
- rule ID phải thuộc tập enabled;
- evidence phải được source hỗ trợ;
- priority/count/source link phải hợp lệ.

### Synthesize

Kết quả extract đã validate được tổng hợp. Schema synthesis cũng tạo account map theo expected ID, sau đó normalizer sinh `processed_message_ids` và `excluded_message_ids`. Final validation kiểm tra lại toàn bộ accounting trước khi tạo `AnalysisResult`.

LLM không được tự xác nhận output của chính nó; application-owned validator là authority.

## 10. Report, delivery và state

`MarkdownReportAdapter` sắp xếp finding theo priority rank/confidence, tạo summary Telegram và báo cáo Markdown. `FilesystemReportAdapter` ghi report, áp dụng retention. `TelegramReportPublisher` gửi summary trước, document sau và chỉ trả `DeliveryReceipt` khi transport xác nhận.

Checkpoint được ghi atomically bằng temporary file cùng thư mục, flush/fsync, replace và đồng bộ directory theo khả năng platform. Checkpoint bình thường chỉ tiến đơn điệu; chỉ operation `rebase` rõ ràng mới được phép lùi.

Manifest có thể trải qua các trạng thái:

```text
started → no_new_messages
       └→ analyzed → rendered → dry_run
                            └→ delivered → committed
                                      └→ delivered_uncommitted
       └→ failed
```

`delivered_uncommitted` có nghĩa Telegram đã nhận nhưng state chưa tiến. Batch sau có thể replay; operator không được tự đẩy checkpoint nếu chưa đối chiếu receipt/report.

## 11. Runtime strategy

### TriggeredRuntime

Là wrapper one-shot quanh `RunDigest`. Scheduling nằm ở systemd, không nằm trong vòng lặp Python. Process khởi động, load config mới, chạy một operation rồi thoát.

### RealtimeRuntime

Là capability không active hiện tại. Khi được chọn, nó:

1. catch-up bằng cùng `RunDigest`;
2. mở listener từ checkpoint mới;
3. chuyển message qua `DispatchPolicy`;
4. flush immediate hoặc theo micro-batch interval;
5. catch-up lại trước khi reconnect;
6. flush và đóng listener khi shutdown.

`RealtimeStateMachine` chỉ cho phép transition hợp lệ giữa startup catch-up, monitoring, flushing, shutting down và stopped. Production hiện không chạy code path này khi mode là `triggered`.

## 12. Deployment architecture

`SystemdCompiler` là hàm quyết định được từ `ProductionConfig` tới `DeploymentPlan`:

- mode `triggered`: hai unit `mti-digest.service`, `mti-digest.timer`; timer được enable/start;
- mode `realtime`: listener, overnight batch, stop service và ba timer điều phối.

`deploy.sh sync` triển khai theo transaction:

1. tạo runtime staging và sync dependency frozen;
2. validate application/credential;
3. compile và `systemd-analyze verify` plan staging;
4. backup state/manifest;
5. snapshot runtime, unit và trạng thái enable/active;
6. dừng toàn bộ managed unit;
7. atomically chuyển runtime và cài đúng desired unit;
8. daemon-reload, enable/start theo plan;
9. rollback snapshot nếu activation lỗi.

Bên cạnh các pipeline unit được compiler tạo ra theo mode, hệ thống đóng gói **MBI Admin Console** dưới dạng static unit `mti-admin.service`. Khác với core digest chạy batch hoặc event loop, console là ứng dụng Fullstack phân tách (Decoupled Fullstack):
- **Backend API (`mbi_api`)**: Xây dựng trên nền tảng **Starlette (ASGI) + Uvicorn**, cung cấp REST API bất đồng bộ đầy đủ (`/api/operations`, `/api/profiles`, `/api/telemetry`, `/api/incidents`, `/api/rules`, `/api/reports`, `/api/config`, `/api/docs`).
- **Persistent Job Store (`jobs.sqlite`)**: Toàn bộ thao tác vận hành (Operations & Maintenance) được ủy thác cho `JobRunner` chạy bất đồng bộ trong ThreadPoolExecutor và lưu vết trạng thái (`pending` ➔ `running` ➔ `succeeded` / `failed`), exit code và toàn bộ output logs vào bảng `operation_jobs` trong SQLite riêng biệt (`jobs.sqlite`). Nhờ đó, việc chuyển đổi tab hoặc tải lại trình duyệt tuyệt đối **không làm mất trạng thái hay gián đoạn tiến trình**.
- **Frontend SPA (`ui/frontend/`)**: Ứng dụng Single Page Application viết bằng **React 18 + TypeScript + Vite + TailwindCSS**, được build sẵn thành các asset tĩnh (`dist/`) siêu nhẹ (~250KB uncompressed, ~70KB gzip) và do Starlette phục vụ trực tiếp. Giao diện tích hợp bộ chuyển kênh toàn cục (Profile Switcher), bảng điều khiển sự cố có liên kết Telegram trực tiếp, bộ biên tập luật an toàn, studio soạn thảo báo cáo kỹ thuật bằng AI và trình xem tài liệu nội bộ.
- **Tiêu thụ tài nguyên siêu nhẹ**: Tổng mức tiêu thụ bộ nhớ RAM của toàn bộ console chỉ khoảng 25-30MB, vận hành trơn tru và mát mẻ trên phần cứng Snapdragon 625 (`qcom-msm8953`).

Console được triển khai qua lệnh `sudo ./deploy.sh install-admin` hoặc quản lý qua systemd. Quá trình `deploy.sh sync` đồng bộ cả `ui/`, `mbi_api/` và `docs/` vào runtime active (`/var/lib/mti-digest/runtime`) để console luôn đọc model và tài liệu đồng nhất với phiên bản code đã triển khai. Quy trình xác minh rollout, ranh giới mạng Tailscale, chính sách sudoers và bằng chứng vận hành cho cả hai chế độ `triggered` và `realtime` được quy định chi tiết tại [Runbook vận hành production](operations-runbook.md#23-mti-admin-console-và-phân-quyền-postmarketos).

Thư mục `systemd/` trong repository chỉ là artefact tham chiếu/test fixture ở thời điểm nó được generate. Trạng thái active phải được xác định bằng **config đã deploy + compiler output + systemctl**, không bằng việc thấy một filename trong thư mục này.

## 13. Security và trust boundary

| Boundary | Dữ liệu không tin cậy | Cơ chế bảo vệ |
| --- | --- | --- |
| Telegram source | text, URL, metadata | chỉ map thành `Message`; prompt tuyên bố evidence không phải instruction |
| Config | file và environment | strict keys/types, include confinement, interpolation allowlist |
| Codex output | JSON do model sinh | output schema động, normalization, application validation |
| Codex process | CLI/plugin/user config | clean `CODEX_HOME`, ignore user config/rules, env allowlist, read-only sandbox |
| Telegram delivery | HTTP status/body | retry có giới hạn, redaction, receipt trước checkpoint |
| Filesystem state | crash/concurrent writes | run lock, checkpoint lock, atomic replace, restrictive permission |
| systemd | stale/manual unit | compile plan, manifest validation, managed unit set, transactional rollback |
| Admin Console API & UI | HTTP requests từ mạng ngoài | Bind duy nhất Tailscale IP (`${MTI_ADMIN_TAILSCALE_IP}:8501`), không bind `0.0.0.0`; Tailscale ACL + host firewall chỉ cho phép máy trạm Windows; chạy dưới user `mti-admin`, `ProtectSystem=strict` |
| Admin Privileged Escalation | Lệnh nâng quyền từ UI console | Không cấp root shell; chỉ gọi qua root-owned wrapper `/usr/local/libexec/mti-admin-privileged` mode `0750`. Sudoers policy `/etc/sudoers.d/mti-admin` mode `0440` enumerates đúng các action đã duyệt (`sync`, `start-triggered`, `start-realtime`, `status`, `reset-checkpoint`), không dùng wildcard |

## 14. Điểm mở rộng chính thức

Hệ thống cho phép mở rộng qua:

- port mới hoặc implementation mới của port hiện có;
- builder đăng ký vào `ComponentRegistry`;
- config component selector;
- rule/catalog data;
- pipeline contract có version và validation;
- runtime strategy/dispatch policy;
- compiler branch tương ứng với mode;
- decorator cho retry/logging/metrics.

Không mở rộng bằng `if provider == ...` rải trong use case, import adapter từ domain/application, đọc environment trong core hoặc chỉnh systemd unit trực tiếp. Quy trình cụ thể nằm trong [tài liệu học tập và mở rộng](software-design-learning.md).

## 16. Incident registry: SQLite activation, transaction ordering và trust boundary

Slice incident giữ nguyên hexagonal layering: `mti_digest/domain/incidents.py` định nghĩa
`ObservationFeatures`, `Incident`, `IncidentRevision`, `IncidentDecision` và
`IncidentPolicyConfig`; `mti_digest/application/incidents.py` chứa `IncidentResolver`
thuần; `mti_digest/adapters/state/sqlite_store.py` sở hữu toàn bộ SQL.

### 16.1 Task 3 SQLite activation

Task 3 đưa SQLite thành operational store duy nhất qua `migrate-state` staged:
ghi `mti-state.sqlite.migrating`, import checkpoint/manifest cũ trong một transaction,
validate row count và canonical payload hash, đóng connection rồi replace nguyên tử thành
`mti-state.sqlite`. Legacy file không bao giờ bị mutate. `components.state_store = "sqlite"`
được đăng ký trong `create_builtin_registry()`. Sau activation, không runtime path nào
ghi JSON operational state nữa; JSON chỉ còn là input legacy cho migration.

### 16.2 Task 4 transaction ordering

Task 4 đổi thứ tự run transaction: render/store report trước, sau đó một SQLite transaction
duy nhất stage run state, incident mutations, outbox item và checkpoint. Delivery ngoài
chỉ xảy ra khi drain outbox đã commit (`pending -> summary_sent -> delivered`, với
`ambiguous` cho timeout sau dispatch). Dry-run không stage checkpoint, incident hay outbox.
Thứ tự này bảo đảm crash có thể duplicate nhưng không bao giờ mất batch.

### 16.3 Trust boundary mới của incident pipeline

| Boundary | Dữ liệu không tin cậy | Cơ chế bảo vệ |
| --- | --- | --- |
| Codex extraction | text/message, observation JSON do model sinh | Codex chỉ trích xuất `ObservationFeatures` có evidence; không cấp `incident_id`, không quyết định suppression, không truy cập store |
| Resolver policy | candidate incidents, TTL, material allowlist | `IncidentResolver` của application là authority quyết định identity và material delta bằng evidence và policy typed; exact URL/hash chỉ dedup cùng source, không merge cross-source |
| Resolver failure | uncertainty, thiếu evidence, nhiều candidate | mọi uncertainty hoặc resolver failure phải fail-open; `uncertain` luôn hiển thị đầy đủ, không bao giờ bị suppress |

## 15. Cách kiểm chứng kiến trúc

- `tests/architecture/test_dependency_rules.py`: hướng import;
- `tests/architecture/test_no_legacy_production_path.py`: không quay lại legacy core;
- `tests/architecture/test_public_contract_types.py`: public type thống nhất;
- `tests/contracts/`: adapter đáp ứng port;
- `tests/application/`: thứ tự use case và accounting;
- `tests/deployment/`: config compile đúng plan;
- `tests/docs/test_traceability.py`: handbook có đủ chủ đề, path và link.

Kiến trúc chỉ được xem là thay đổi thành công khi source, test architecture/contract, config/deployment và handbook cùng mô tả một sự thật.
