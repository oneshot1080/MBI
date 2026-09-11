# Kiến trúc hệ thống MBI

> **MBI — MB Intelligence**: Nền tảng thu thập và phân tích thông minh tin tức đa luồng theo kiến trúc Profile-First. Hệ thống tích hợp sẵn các domain profile chuyên biệt: **MTI — MB Threat Intelligence** (An ninh mạng & Mối đe doạ) và **SNI — Service Intelligence** (Chất lượng Dịch vụ & CSKH), đồng thời cho phép mở rộng không giới hạn các kênh giám sát mới (`mti-x`, v.v.).

Tài liệu này mô tả kiến trúc đang tồn tại trong source tại commit hiện hành. Nó phân biệt rõ **capability được code hỗ trợ** với **mode production đang active**: hệ thống hỗ trợ `triggered` và `realtime`, còn production hiện dùng `triggered` cho tất cả các profile active.

## 1. Bối cảnh và trách nhiệm hệ thống

MBI giải quyết bài toán giám sát thông tin đa kênh với yêu cầu kiểm toán và độ tin cậy cao:

```text
Telegram source channels (MTI source / SNI source / etc.)
        │ message, metadata, source URL
        ▼
MB Intelligence Engine (Profiles: MTI, SNI, ...)
        │ validated findings + summary + Markdown report
        ▼
Telegram destination chats (MTI alert / SNI alert / etc.)
```

Hệ thống chịu trách nhiệm:

- đọc message mới sau checkpoint mà không làm thay đổi source;
- áp dụng rule và catalog đã version hoá theo từng channel profile độc lập;
- buộc LLM account đủ từng message ID;
- đối chiếu và loại trùng sự cố xuyên batch qua Incident Registry ở chế độ `incidents.mode = "enforce"`;
- tạo report và evidence có thể truy ngược;
- gửi summary và document tới đúng đích của từng profile qua cơ chế outbox an toàn;
- commit checkpoint theo đúng thứ tự an toàn, cô lập trạng thái SQLite vật lý theo từng kênh (`/var/lib/mti/mti-state.sqlite`, `/var/lib/sni/sni-state.sqlite`);
- tạo manifest cho mọi trạng thái quan trọng;
- biên dịch config runtime thành deployment plan systemd độc lập (`mbi-mti.service`, `mbi-mti.timer`, `mbi-sni.service`, `mbi-sni.timer`).

Hệ thống không chịu trách nhiệm:

- crawl web hoặc xác minh tin ngoài evidence được cung cấp;
- tự thay đổi rule từ nội dung message;
- bảo đảm exactly-once qua ranh giới Telegram và SQLite (chấp nhận at-least-once an toàn);
- quản trị user/channel Telegram;
- tự hot-reload config trong một process đang chạy.

## 2. Phong cách kiến trúc

Đây là **modular monolith theo hexagonal architecture (Ports and Adapters)**:

- `domain` chứa ngôn ngữ nghiệp vụ trung lập với provider;
- `application` chứa use case và port do core sở hữu;
- `adapters` chuyển API/format bên ngoài sang port;
- `composition` là nơi duy nhất chọn và nối implementation;
- `runtime` điều phối lifecycle theo mode;
- `configuration` khám phá và biến bundle TOML thành object graph bất biến;
- `deployment` biến cùng config đó thành unit systemd độc lập cho từng profile.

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
  │                    │                  │
  └────────────────────┴──────────────────┘
                       ▲
                       │
                      CLI

deployment ──► configuration + deployment models
```

Ý nghĩa của mũi tên: module ở đầu mũi tên có thể được import; core không quay ngược để import adapter. `composition` được phép biết cả port và implementation vì đây là composition root.

## 3. Cây thư mục và quyền sở hữu

```text
MBI/
├── README.md
├── config/
│   ├── platform.toml            Cấu hình shared runtime, không chứa business profile
│   ├── templates/profile/       Skeleton template trung lập để tạo profile mới
│   └── profiles/                Cấu hình và prompts tách biệt theo từng channel profile
│       ├── mti/                 Bundle MTI: rules, providers, runtime, service, prompts
│       │   ├── profile.toml     Metadata định danh, tên hiển thị, version
│       │   ├── service.toml     Mode, timezone, active days, lịch chạy
│       │   ├── runtime.toml     Đường dẫn SQLite (/var/lib/mti-state.sqlite), work, report
│       │   ├── components.toml  Component implementation selector
│       │   ├── pipeline.toml    Giới hạn chunking và batch window
│       │   ├── providers.toml   Telegram source/destination, LLM runner
│       │   ├── rules.toml       Catalog thực thể, từ khóa và priorities
│       │   ├── resilience.toml  Timeout và retry policy
│       │   ├── retention.toml   Chính sách dọn dẹp báo cáo cũ
│       │   ├── incidents.toml   Cấu hình deduplication và Incident Registry
│       │   └── prompts/         System prompts chuyên biệt (extract, synthesize)
│       └── sni/                 Bundle SNI: hoàn toàn self-contained tương tự MTI
│           └── profile.toml     Metadata SNI (/var/lib/sni/sni-state.sqlite)
├── mbi/
│   ├── domain/                  Entities, value objects và dữ liệu nghiệp vụ bất biến
│   │   ├── models.py            Message, Checkpoint, Finding, Manifest...
│   │   └── incidents.py         ObservationFeatures, Incident, IncidentDecision...
│   ├── application/             Use cases, ports và validation logic
│   │   ├── ports.py             Capability Protocol do core định nghĩa
│   │   ├── incident_ports.py    Protocol cho Incident Registry và Outbox
│   │   ├── run_digest.py        Use case batch và delivery invariant
│   │   └── incidents.py         IncidentResolver thuần nghiệp vụ
│   ├── configuration/           Khám phá, nạp và xác thực cấu hình
│   │   ├── discovery.py         Quét và load tự động config/profiles/<id>/
│   │   ├── models.py            Immutable typed profile config
│   │   ├── loader.py            Nạp bundle self-contained theo thư mục profile
│   │   └── validation.py        Kiểm tra tính nhất quán và schema
│   ├── composition/             Composition root và registry
│   │   ├── registry.py          Component registry và builder protocols
│   │   ├── builtins.py          Đăng ký các adapter mặc định
│   │   └── application.py       Application factory theo profile rõ ràng
│   ├── adapters/                Cài đặt cụ thể các port ngoại vi
│   │   ├── source/telegram.py   Telegram client reader
│   │   ├── analysis/codex.py    Codex LLM transport và parser
│   │   ├── publishing/telegram.py Telegram Bot API publisher
│   │   ├── report/markdown.py   Renderer báo cáo Markdown
│   │   ├── report/filesystem.py Lưu trữ và dọn dẹp file report
│   │   └── state/sqlite_store.py SQLiteOperationalStore hợp nhất checkpoint, outbox, incident
│   ├── runtime/                 Chiến lược thực thi
│   │   ├── triggered.py         One-shot batch execution strategy
│   │   ├── realtime.py          Catch-up / listen / flush strategy
│   │   └── contracts.py         RuntimeStrategy protocol
│   ├── deployment/              Biên dịch systemd đa profile
│   │   ├── models.py            DeploymentPlan, SystemdUnit, PlatformPaths
│   │   └── systemd_compiler.py  Biên dịch mbi-<profile>.service/timer
│   ├── prompts/                 Prompts mặc định
│   ├── schemas/                 JSON Schema cho extract và synthesize
│   ├── cli.py                   Giao diện dòng lệnh trung lập `python -m mbi`
│   └── errors.py                Hệ thống exception phân cấp
├── mbi_api/                     Starlette ASGI backend cho Admin Console
├── ui/                          Control plane frontend (React 18 + Vite) và helpers
├── scripts/                     Công cụ quản trị, maintenance
│   ├── migrate_mbi_layout.py    Di trú an toàn state SQLite và reports sang layout mới
│   ├── check_production_readiness.py Kiểm tra sẵn sàng production
│   └── mbi_admin_privileged.py  Runner đặc quyền được kiểm soát qua sudoers
├── systemd/                     Template tham chiếu
│   ├── mbi-admin.service        Service quản lý Admin Console chạy nền
│   └── mbi-admin.sudoers        Chính sách sudoers bảo mật tối thiểu
├── tests/                       Test suite toàn diện
├── deploy.sh                    Script deploy transactional, layout migration, rollback
└── pyproject.toml               Cấu hình project, dependency và linters
```

Một file mới phải được đặt theo **trách nhiệm sở hữu**, không theo nơi caller tình cờ dùng nó. Ví dụ: JSON output validation thuộc application pipeline, còn subprocess Codex thuộc adapter.

Các path cần nhớ khi điều hướng hoặc truy vấn GitNexus:

| Path | Trách nhiệm |
| --- | --- |
| `config/platform.toml` | Cấu hình nền tảng, đường dẫn shared runtime |
| `config/profiles/mti/profile.toml` | Metadata định danh profile MTI |
| `config/profiles/mti/service.toml` | Mode và schedule của MTI |
| `config/profiles/mti/runtime.toml` | Database SQLite (`/var/lib/mti-state.sqlite`), work, report MTI |
| `config/profiles/mti/components.toml` | Component selector cho MTI |
| `config/profiles/mti/pipeline.toml` | Giới hạn chunk của MTI |
| `config/profiles/mti/providers.toml` | Provider Telegram, Codex cho MTI |
| `config/profiles/mti/rules.toml` | Rules và priorities an ninh mạng của MTI |
| `config/profiles/mti/resilience.toml` | Timeout và retry policy của MTI |
| `config/profiles/mti/retention.toml` | Chính sách lưu trữ report của MTI |
| `config/profiles/mti/incidents.toml` | Cấu hình Incident Registry của MTI |
| `config/profiles/sni/profile.toml` | Metadata định danh profile SNI |
| `config/templates/profile/` | Skeleton template chuẩn tạo profile mới |
| `mbi/domain/` | Provider-neutral domain models |
| `mbi/application/` | Ports và use cases cốt lõi |
| `mbi/configuration/` | Typed profile configuration & discovery |
| `mbi/composition/` | Dependency injection và application builder |
| `mbi/adapters/` | External implementations (Telegram, Codex, SQLite) |
| `mbi/runtime/` | Lifecycle strategies (Triggered, Realtime) |
| `mbi/deployment/` | Systemd deployment compiler |
| `mbi/prompts/` | Trusted LLM instructions |
| `mbi/schemas/` | Structured output JSON contracts |
| `mbi/cli.py` | Operational command line interface |
| `mbi/errors.py` | Shared error taxonomy |
| `scripts/` | Maintenance scripts |
│ `scripts/migrate_mbi_layout.py` | Script di trú layout dữ liệu an toàn |
| `systemd/` | Reference service artefacts |
| `systemd/mbi-admin.service` | Unit service cho Admin Console |
| `systemd/mbi-admin.sudoers` | Chính sách sudoers least-privilege cho mbi-admin |
| `ui/` | Admin Console React frontend và API helpers |
| `tests/` | Toàn bộ kiểm thử hệ thống |
| `deploy.sh` | Transactional deployment, layout migration và rollback |

## 3.1. Kiến trúc Trừu tượng hoá Profile (Profile Abstraction & Channel Isolation)

MBI tổ chức các kênh nghiệp vụ theo mô hình **Profile-First**:
- **Cấu trúc thư mục độc lập**: Mỗi kênh sở hữu một bundle tự chứa tại `config/profiles/<id>/`:
  - `profile.toml`: Metadata nhận diện, tên hiển thị, domain.
  - `service.toml`: Lịch trình kích hoạt riêng biệt (ví dụ: MTI 60 phút, SNI 10 phút).
  - `rules.toml`: Chứa bộ danh mục thực thể, từ khóa và thang điểm ưu tiên của kênh (MTI tập trung CVE/Malware, SNI tập trung gián đoạn dịch vụ số).
  - `providers.toml`: Nguồn đọc Telegram, nhóm đích Telegram, và LLM runner riêng cho profile.
  - `runtime.toml`: Khai báo đường dẫn state độc lập (`/var/lib/mti-state.sqlite`, `/var/lib/sni/sni-state.sqlite`). Trên production, đường dẫn MTI là symlink tới file vật lý `/var/lib/mti/mti-state.sqlite` để thư mục chứa WAL/SHM có quyền ghi phù hợp.
  - `prompts/extract.md` & `prompts/synthesize.md`: System prompt hướng dẫn LLM trích xuất và tổng hợp theo nghiệp vụ kênh.
- **Cô lập trạng thái (State & Incident Isolation)**:
  - Mỗi profile sở hữu database SQLite riêng biệt, lưu trữ độc lập Checkpoint, Run Manifests, Delivery Outbox và Incident Registry.
  - Quá trình rebase, replay hoặc checkpoint reset của kênh này tuyệt đối không ảnh hưởng đến vị trí đọc hay lịch sử của kênh khác.
- **Tương thích CLI và Web Console**:
  - Module `mbi.composition.application` cung cấp `build_profile_application(profile_id, environ)` để khởi tạo Application graph theo đúng profile.
  - Tất cả các lệnh CLI (`mbi run`, `mbi status`, `mbi validate`, `mbi probe-delivery`) đều bắt buộc cờ `--profile` (`-p`).
  - Giao diện Admin Console cung cấp bộ chuyển đổi kênh (Profile Selector) cho phép quản trị viên tương tác trực tiếp với từng kênh độc lập.

## 4. Domain model

`mbi/domain/models.py` và `mbi/domain/incidents.py` định nghĩa các giá trị bất biến bằng frozen dataclass:

| Nhóm | Kiểu chính | Vai trò |
| --- | --- | --- |
| Input | `Message`, `Checkpoint` | Message trung lập provider và vị trí nguồn đã commit |
| Policy | `AnalysisRule`, `AnalysisPolicy`, `BatchWindow` | Rule projection và giới hạn xử lý |
| Analysis | `ChunkResult`, `Finding`, `DuplicateGroup`, `AnalysisResult` | Kết quả đã qua validation |
| Incidents | `ObservationFeatures`, `Incident`, `IncidentRevision`, `IncidentDecision` | Thực thể theo dõi sự cố và loại trùng |
| Report | `ReportContext`, `RenderedReport` | Metadata tin cậy và artifact sẵn sàng gửi |
| Audit | `RunManifest`, `RunOutcome`, `DeliveryReceipt`, `DeliveryOutboxItem` | Trạng thái durable và outbox delivery |

Domain không chứa Telegram client, aiohttp session, filesystem path production hay subprocess Codex. Một adapter có thể thay đổi mà không đổi ý nghĩa của `Message`, `Finding`, `Incident` hoặc `Checkpoint`.

## 5. Port và capability

`mbi/application/ports.py` và `mbi/application/incident_ports.py` chia interface theo capability nhỏ:

- `MessageSource`: fetch sau checkpoint và lấy latest ID;
- `RealtimeMessageSource`: thêm listener có thể đóng;
- `RecentMessageSource`, `UnreadMessageSource`: capability bảo trì riêng;
- `OperationalStore`: SQLite store hợp nhất quản lý Checkpoint, Manifest, Incidents và Delivery Outbox;
- `RunLock`: mutual exclusion;
- `Analyzer`: extract và synthesize typed result;
- `IncidentResolver`: đối chiếu observation và đưa ra quyết định loại trùng;
- `ReportRenderer`: domain result → transport-neutral report;
- `ReportStore`: persist report;
- `ReportPublisher`: gửi report và trả receipt.

Use case cụ thể luôn type theo interface nhỏ nhất có thể. Đây là cách triệt để tuân thủ Interface Segregation Principle (ISP).

## 6. Composition root và object graph

`build_profile_application(profile_id, environ)` thực hiện đúng ba việc:

1. `load_profile_config(profile_dir, environ)` nạp `ProfileConfig` bất biến;
2. `create_builtin_registry()` tạo registry cục bộ, không dùng mutable global;
3. `ApplicationFactory.create()` resolve tên component từ config và dựng `Application` cho profile được chỉ định.

Object graph mặc định của mỗi profile:

```text
Application (scoped to profile_id)
├── TelegramMessageSource
├── CodexAnalysisAdapter
│   └── AnalysisPipeline
│       └── RetryingAnalysisBackend
│           └── CodexCliAnalyzer
├── MarkdownReportAdapter
├── SQLiteOperationalStore (database riêng của profile)
│   ├── CheckpointStore
│   ├── RunManifestStore
│   ├── IncidentStore
│   └── DeliveryOutboxStore
├── IncidentResolver (enforce deduplication)
├── publisher builder ──► TelegramReportPublisher per HTTP session
├── report-store builder ──► FilesystemReportAdapter per report directory
└── dispatch-policy builder
    ├── ImmediateDispatchPolicy
    └── MicroBatchDispatchPolicy
```

Publisher được build theo HTTP session của mỗi operation để không giữ session sống ngoài lifecycle. Registry được tạo riêng cho từng application instance.

## 7. Bundle cấu hình

Mỗi profile tại `config/profiles/<id>/` tự chứa đầy đủ các file cấu hình TOML cần thiết:
- Không merge ngầm định từ profile khác;
- Chứa đúng các responsibility table;
- Không có key lạ;
- Secret được quản lý tại `/etc/mbi/mbi.env`, cấu hình profile chỉ chứa tên placeholder (ví dụ `MTI_BOT_TOKEN`, `SNI_BOT_TOKEN`).

Kết quả nạp là một `ProfileConfig` frozen. `bundle_hash` được tính từ toàn bộ cấu hình để gắn chặt kết quả phân tích với phiên bản luật tương ứng.

## 8. Luồng batch `triggered` đang active

Production biên dịch thành các systemd units độc lập:

```text
mbi-mti.timer (07:00 ... 18:00, mỗi 60 phút)
  └── mbi-mti.service (oneshot)
      └── python -m mbi run --profile mti

mbi-sni.timer (08:00 ... 19:00, mỗi 10 phút)
  └── mbi-sni.service (oneshot)
      └── python -m mbi run --profile sni
```

CLI dựng `Application`, rồi `Application.run()` thực thi transaction logic an toàn:

```text
acquire run.lock
  → load checkpoint từ SQLite
  → write started manifest
  → source.fetch_after(checkpoint)
  → no messages? write no_new_messages và kết thúc
  → analyze chunks qua Codex
  → resolve incidents đối chiếu SQLite (incidents.mode = "enforce")
  → render + persist report ra disk
  → ghi nhận run, incident revisions, outbox item vào SQLite transaction
  → dry-run? hoàn thành tại đây
  → drain outbox: gửi Telegram Bot API (summary + report)
  → nhận delivery receipt xác nhận
  → commit checkpoint và đánh dấu outbox delivered
  → release lock
```

Run ID là hash của `rules_hash` và canonical message JSON, bảo đảm tính xác định và khả năng replay nhất quán.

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

### Accounting validation

Validator bắt buộc:

- tập ID output bằng chính xác tập ID input (100% accounting);
- mỗi ID chỉ có một disposition;
- rule ID phải thuộc tập enabled;
- evidence phải được source hỗ trợ.

### Synthesize

Kết quả extract đã validate được tổng hợp. Schema synthesis tạo account map theo expected ID, sau đó normalizer sinh `processed_message_ids` và `excluded_message_ids`. Final validation kiểm tra lại toàn bộ accounting trước khi tạo `AnalysisResult`.

## 10. Report, delivery và state

`MarkdownReportAdapter` sắp xếp finding theo priority rank/confidence, tạo summary Telegram và báo cáo Markdown. `FilesystemReportAdapter` ghi report vào thư mục profile, áp dụng retention. `TelegramReportPublisher` gửi summary trước, document sau và chỉ trả `DeliveryReceipt` khi transport xác nhận.

SQLite store vật lý (`/var/lib/mti/mti-state.sqlite`, `/var/lib/sni/sni-state.sqlite`) lưu trữ đồng thời:
- Checkpoint đơn điệu;
- Run audit history;
- Incident registry và material revisions;
- Delivery outbox tracking.

## 11. Runtime strategy

### TriggeredRuntime

Là wrapper one-shot quanh `RunDigest`. Scheduling nằm ở systemd (`mbi-mti.timer`, `mbi-sni.timer`), không nằm trong vòng lặp Python. Process khởi động, load config mới, chạy một operation rồi thoát.

### RealtimeRuntime

Là capability không active hiện tại. Khi được chọn, nó:

1. catch-up bằng cùng `RunDigest`;
2. mở listener từ checkpoint mới;
3. chuyển message qua `DispatchPolicy`;
4. flush immediate hoặc theo micro-batch interval;
5. catch-up lại trước khi reconnect;
6. flush và đóng listener khi shutdown.

Production hiện không chạy code path này khi mode là `triggered`. Cấu hình `service.realtime.continuous = true` mở rộng capability này cho phép listener chạy liên tục 24/7 dưới dạng daemon (`mbi-<id>-realtime.service`) với cơ chế tự phục hồi kết nối Telethon và ghi nhận lịch sử tác vụ, song song với cơ chế kích hoạt định kỳ của triggered timer.

## 12. Deployment architecture

`SystemdCompiler` là hàm quyết định chuyển từ `ProfileConfig` sang `DeploymentPlan`:

- Mỗi profile compile thành cặp unit: `mbi-<id>.service` và `mbi-<id>.timer`.
- Lịch trình OnCalendar được tạo chuẩn xác: MTI (12 mốc, 07:00–18:00, 60m), SNI (67 mốc, 08:00–19:00, 10m).
- Unit service chạy dưới user `mbi`, nạp biến môi trường `/etc/mbi/mbi.env`.

`deploy.sh sync` triển khai theo transaction cấp platform. `deploy.sh activate-profile <id>` cài đặt và kích hoạt riêng từng profile.

Bên cạnh các digest unit, nền tảng vận hành **Admin Console** dưới dạng static unit `mbi-admin.service`:
- **Backend API (`mbi_api`)**: Xây dựng trên nền tảng **Starlette (ASGI) + Uvicorn**, cung cấp REST API bất đồng bộ theo profile scope (`/api/profiles/{id}/operations`, `/api/profiles/{id}/status`, `/api/profiles/{id}/incidents`, `/api/profiles/{id}/rules`, `/api/profiles/{id}/reports`, `/api/profiles/{id}/config`).
- **Persistent Job Store (`jobs.sqlite` / `job_store.py`)**: Lưu trữ lịch sử thao tác vận hành của từng profile cho cả tương tác thủ công từ Admin Console và các tiến trình nền service units (`mbi-mti-realtime.service`, `mbi-sni-realtime.service`). Lưu giữ trạng thái (`running`, `succeeded`, `failed`, `interrupted`), exit code, thời gian và log output đã redact.
- **Frontend SPA (`ui/frontend/`)**: Viết bằng **React 18 + TypeScript + Vite + TailwindCSS**, compile thành static files trong `ui/frontend/dist/`. Cung cấp Profile Switcher toàn cục, dashboard telemetry, incident explorer, studio biên tập cấu hình an toàn, và Report Generator xem trước báo cáo.

Quá trình `deploy.sh sync` đồng bộ `mbi/`, `mbi_api/`, `config/`, `ui/` và `docs/` vào runtime active (`/var/lib/mbi/runtime`).

## 13. Security và trust boundary

| Boundary | Dữ liệu không tin cậy | Cơ chế bảo vệ |
| --- | --- | --- |
| Telegram source | text, URL, metadata | chỉ map thành `Message`; prompt tuyên bố evidence không phải instruction |
| Config | file và environment | strict keys/types, isolation theo thư mục profile, không đọc secret trực tiếp |
| Codex output | JSON do model sinh | output schema động, normalization, application validation |
| Codex process | CLI/plugin/user config | clean `CODEX_HOME`, ignore user config/rules, env allowlist, read-only sandbox |
| Telegram delivery | HTTP status/body | retry có giới hạn, redaction, outbox receipt trước checkpoint |
| SQLite state | crash/concurrent writes | PRAGMA WAL, foreign keys, transaction ACID, file permissions `0660` |
| systemd | stale/manual unit | compile plan, manifest validation, managed unit set, transactional rollback |
| Admin Console API & UI | HTTP requests từ mạng ngoài | Bind duy nhất Tailscale IP (`${MBI_ADMIN_TAILSCALE_IP}:8501`), không bind `0.0.0.0`; Tailscale ACL + host firewall chỉ cho phép máy trạm Windows; chạy dưới user `mbi-admin`, `ProtectSystem=strict` |
| Admin Privileged Escalation | Lệnh nâng quyền từ UI console | Không cấp root shell; chỉ gọi qua root-owned wrapper `/usr/local/libexec/mbi-admin-privileged` mode `0750`. Sudoers policy `/etc/sudoers.d/mbi-admin` mode `0440` enumerates đúng các action đã duyệt, không dùng wildcard |

## 14. Điểm mở rộng chính thức

Hệ thống cho phép mở rộng qua:

- Thêm profile mới bằng cách tạo thư mục `config/profiles/<new_id>/` từ template `config/templates/profile/`;
- port mới hoặc implementation mới của port hiện có;
- builder đăng ký vào `ComponentRegistry`;
- config component selector;
- rule/catalog data riêng theo từng profile;
- pipeline contract có version và validation;
- compiler branch tương ứng với mode.

Không mở rộng bằng `if profile_id == ...` rải trong application core. Mọi quy trình mở rộng tuân thủ hướng dẫn tại [Học tập và mở rộng hệ thống](software-design-learning.md).

## 15. Cách kiểm chứng kiến trúc

- `tests/architecture/test_dependency_rules.py`: hướng import;
- `tests/architecture/test_no_legacy_production_path.py`: không quay lại legacy core;
- `tests/architecture/test_public_contract_types.py`: public type thống nhất;
- `tests/contracts/`: adapter đáp ứng port;
- `tests/application/`: thứ tự use case và accounting;
- `tests/deployment/`: config compile đúng plan;
- `tests/docs/test_traceability.py`: handbook có đủ chủ đề, path và link.

Kiến trúc chỉ được xem là thay đổi thành công khi source, test architecture/contract, config/deployment và handbook cùng mô tả một sự thật.

## 16. Profile lifecycle trong Admin Console

`mbi_api/profile_transactions.py` là application service sở hữu vòng đời bundle
profile. Admin Console không sửa file trực tiếp và không tự nhận systemd
command từ request.

Luồng tạo/sửa:

```text
React ProfilesPage
  → /api/profiles
  → ProfileConfigTransaction
  → stage template/bundle
  → validate toàn bộ profile
  → atomic replace
  → Git commit + audit
  → pending deployment
```

`id` được kiểm tra bằng allowlist path-safe và bất biến sau khi tạo. Metadata
(`name`, `domain`, `description`, `enabled`) đi qua CRUD endpoint; config,
prompt và rules vẫn đi qua các endpoint chuyên biệt của profile.

Luồng xoá yêu cầu xác nhận, dừng/vô hiệu hóa các unit được tạo theo profile,
backup bundle vào `.profile-backups/`, rồi mới Git remove. Database, checkpoint,
reports, logs, work và locks dưới runtime path không bị xoá. Nếu lifecycle
control thất bại thì bundle vẫn tồn tại và transaction dừng trước Git removal.

Sau mutation, deployment chưa tự chạy. Quản trị viên dùng operation `sync`
được allowlist để áp dụng inventory mới. Đây là ranh giới giữa thay đổi cấu
hình đã commit và side effect lên systemd.

### Profile Workspace và phạm vi thao tác

`ProfilesPage` là điểm vào của một profile, không phải một màn hình metadata
độc lập. Khi chọn profile, workspace hiển thị mode, timezone, nguồn, đích,
analyzer, số rule, runtime state và database path; các nút điều hướng giữ cùng
`activeProfile` khi mở các màn hình chuyên trách:

| Mục tiêu | Màn hình | Endpoint chính |
| --- | --- | --- |
| Config TOML, prompts và trạng thái secret | Config | `/api/profiles/{id}/config`, `/api/profiles/{id}/prompts` |
| Rule, priority, catalog và raw TOML | Rules | `/api/profiles/{id}/rules` và các mutation con |
| Incident Registry | Incidents | `/api/profiles/{id}/incidents` |
| Operation và persistent job | Operations | `/api/profiles/{id}/operations`, `/api/profiles/{id}/operations/run`, `/api/operations/jobs` |
| Soạn thảo, preview và xuất báo cáo Word | Report Generator | `/api/profiles/{id}/reports`, `/api/reports/preview`, `/api/reports/render` |

Mọi mutation trả về `commit`, `bundle_hash` và `deployment_state = "pending"`.
Điều đó nói rõ cho UI rằng Git/config đã đổi nhưng systemd chưa nhận bundle mới.
Không có màn hình nào được phép sửa secret; secret chỉ được kiểm tra trạng thái
và thay đổi bằng SSH trên server.

### Report Generator và quy trình soạn thảo đa nguồn

Admin Console tích hợp màn hình Report Generator (`/reports`) cho phép:
1. **Thu thập đa nguồn:** Ghép nối tin tức từ nhiều URL bài viết, tin nhắn Telegram hoặc trích xuất IOC (IP, domain, SHA256, CVE) tự động;
2. **Soạn thảo có cấu trúc:** Hỗ trợ form biên tập chuyên sâu cho báo cáo lỗ hổng (`Vulnerability Report`) và chiến dịch tấn công;
3. **Xem trước tức thì trên trình duyệt (Browser Preview):** Render modal xem trước báo cáo Markdown/HTML trước khi xuất bản mà không cần tải file về máy;
4. **Kết xuất Word chuẩn hoá (.docx):** Tích hợp engine `docx_renderer.py` với template chuẩn (`flaw_template.docx`), tự động đặt tên file định danh chuyên nghiệp theo cấu trúc `[Mã_báo_cáo] Tiêu_đề.docx`.

### Bộ lọc sự cố và hiển thị theo múi giờ

Incident Feed trên giao diện Admin Console được trang bị các tính năng mở rộng:
- **Bộ lọc thời gian linh hoạt:** Cho phép xem nhanh sự cố phát sinh trong ngày (`today`), sắp xếp theo mức độ nghiêm trọng hoặc sự cố mới nhất (`latest`);
- **Dấu thời gian chuẩn hoá:** Tự động chuyển đổi và hiển thị thời gian theo múi giờ cấu hình của profile (`Asia/Ho_Chi_Minh` / `vi-VN`);
- **Phân trang Cursor-based:** Cố định 12 thẻ sự cố mỗi trang, đảm bảo tốc độ phản hồi cao và độ ổn định khi số lượng sự cố trong SQLite tăng lớn.

### Config bundle schema-driven UI

Mọi file TOML trong profile bundle được hiển thị qua cùng một pipeline:

```text
TOML + @doc comments
  → ui/_lib/config_bundle.py:parse_toml_doc
  → ConfigFormSchema từ API
  → React ConfigFieldEditor
  → typed parameters
  → update_toml_parameters (giữ comment/layout)
  → ProfileConfigTransaction
  → application validation
  → deployment_state = pending
```

`components.toml` không còn là ngoại lệ kiến trúc. Các lựa chọn implementation
của component vẫn được lấy động từ `ComponentRegistry`, còn các file khác dùng
kiểu giá trị đã parse, metadata `@doc` và `CONFIG_FIELD_SCHEMA` để chọn control.
Frontend không tự dựng TOML và không yêu cầu operator nhập JSON.

Khi thêm một key cấu hình:

1. Thêm key và `# @doc:` vào đúng file TOML.
2. Nếu key là enum, có requiredness đặc biệt hoặc cần control riêng, thêm schema
   entry trong `CONFIG_FIELD_SCHEMA`.
3. Nếu chỉ là string, number, boolean hoặc list chuẩn, dùng type inference.
4. Bổ sung test parser/API nếu key ảnh hưởng contract.
5. UI tự hiển thị field sau khi API trả `form_schema`.

API vẫn giữ nhánh nhận raw `content` cho script bảo trì hiện hữu; Config UI chỉ
gửi `parameters` typed. Secrets không thuộc form schema và vẫn do system admin
quản lý qua environment file trên server.

Trước khi xoá, UI gọi `GET /api/profiles/{id}/delete-preflight`. Endpoint này
chỉ đọc và trả về unit active/enabled, backup directory và các runtime path sẽ
được giữ lại. Sau khi người quản trị xác nhận, transaction mới dừng/vô hiệu
hóa unit, backup bundle và xoá profile config. Operational state không thuộc
profile bundle nên không bị xoá theo thao tác này.

## 17. Hợp đồng dữ liệu Profile đã xác minh (Verified Profile Contracts)

Kiến trúc Profile Contract đảm bảo tính độc lập giữa các domain profile (MTI, SNI) và tính nhất quán giữa trích xuất dữ liệu, chính sách quy tắc và giao diện người dùng:

### 17.1. Cô lập Summary Contract và AI Operational Reports

- **Summary Contract (`summary.toml`):** Định nghĩa cấu trúc tóm tắt giám sát chuyên biệt cho từng profile. Dữ liệu tóm tắt này chỉ áp dụng cho Incident Cards trên Admin Console và thông báo Digest gửi qua kênh Telegram đích.
- **AI Operational Reports:** Báo cáo phân tích chuyên sâu (operational Markdown reports) duy trì quy trình prompt/template độc lập qua `prompts/synthesize.md`, không phụ thuộc vào schema `summary.toml` của kênh giám sát.

### 17.2. Quyền uy quy tắc và Ngữ nghĩa mức độ nghiêm trọng (Rule-Authoritative Severity)

- Mức độ nghiêm trọng (`severity`) của Incident Card được xác định duy nhất từ các quyết định rule đã lưu trong `rule_policy_snapshots` và `observation_rule_decisions`.
- **Dữ liệu lịch sử (Legacy Incidents):** Các incident cũ chưa có snapshot quyết định rule sẽ hiển thị `severity = "UNKNOWN"` kèm chỉ báo `legacy_rule_trace_missing = true` ("Dữ liệu lịch sử chưa có rule trace"). Cột `priority` cũ trong bảng `incidents` được bảo lưu thuần tuý cho mục đích kiểm toán (audit trail), tuyệt đối không suy diễn thành severity.

### 17.3. Thu nhận quy tắc và Mờ hoá dữ liệu Profile (Rule Admission & Opaque Mapping)

- **Rule Admission:** Các quy tắc có thể khai báo bảng `admission` để ràng buộc điều kiện kích hoạt theo giá trị trường metadata (ví dụ: `service-outage-critical` bắt buộc `admission = { scope = ["widespread"] }`). Nếu tin nhắn không thoả mãn điều kiện admission, rule sẽ bị loại trừ.
- **Opaque Profile Data:** Framework dùng chung `mbi` xử lý `profile_data` như một mapping mờ (`Mapping[str, Any]`), không hardcode các trường nghiệp vụ của SNI (`service`, `symptom`, `scope`) vào generic core. Metadata trường (`x-mbi-fields`) được khai báo động trong `schemas/extraction.schema.json` của từng profile để phục vụ form Admin Console và validation.
