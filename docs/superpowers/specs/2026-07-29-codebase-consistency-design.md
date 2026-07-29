# Thiết kế chuẩn hóa toàn bộ codebase

> **Trạng thái: lịch sử, đã hoàn tất/thay thế.** File này lưu thiết kế trước khi thực thi; không dùng để vận hành, lấy path production hoặc suy ra trạng thái code hiện tại. Dùng `docs/README.md` và handbook active thay thế.

## 1. Mục tiêu

Codebase phải chỉ còn một kiến trúc production, có hướng phụ thuộc rõ ràng,
đọc được từ các file trừu tượng cao và có thể thay source, LLM, publisher,
state store, runtime mode hoặc một bước pipeline mà không sửa nghiệp vụ lõi.

Thiết kế này kế thừa các bất biến production hiện có:

- chỉ commit checkpoint sau khi báo cáo đã được gửi thành công;
- không bỏ sót hoặc tính một Telegram message nhiều hơn một lần;
- giữ tương thích dữ liệu với `state.json` và run manifest đang deploy;
- triggered và realtime dùng chung application core;
- config production là nguồn sự thật duy nhất cho component, lịch chạy và
  deployment;
- Telegram message và kết quả LLM đều là dữ liệu không tin cậy.

## 2. Vấn đề hiện tại

Repository đã có các package `domain`, `application`, `adapters`,
`composition`, `runtime`, `configuration` và `deployment`, nhưng migration
chưa hoàn tất:

- `domain.models` vẫn import `MessageRecord` từ model legacy;
- application layer vẫn dùng `AppConfig`, `ChunkResult`, `ReportContext`,
  `RunManifest`, `Any` và `object`;
- `ports.py` và `run_ports.py` khai báo trùng source/checkpoint contract;
- source, analyzer, renderer và publisher adapter vẫn kế thừa hoặc ủy quyền
  trực tiếp cho class legacy;
- composition root có `create_legacy_pipeline` và truy cập
  `source.legacy_source`;
- config production vẫn phải include một “legacy rule document”;
- CLI, bootstrap và scripts còn biết concrete implementation hoặc legacy
  facade;
- systemd compiler và runbook vẫn sinh `CODEX_HOME` khác với cấu hình
  production đã được cô lập;
- architecture test mới chỉ kiểm tra một phần source text, chưa kiểm tra toàn
  bộ import graph và object graph production.

Hệ quả là Open/Closed và Dependency Inversion mới chỉ đạt hình thức; thêm
provider hoặc pipeline stage vẫn phải sửa nhiều tầng không liên quan.

## 3. Kiến trúc đích

```text
CLI / systemd
      |
      v
Composition Root ---- Configuration Bundle
      |
      v
Runtime Strategy (triggered | realtime)
      |
      v
RunDigest use case
      |
      +--> MessageSource port
      +--> AnalysisPipeline port
      +--> ReportRenderer port
      +--> ReportStore port
      +--> ReportPublisher port
      +--> CheckpointRepository port
      +--> RunManifestRepository port
```

Hướng phụ thuộc bắt buộc:

```text
domain <- application <- runtime
   ^          ^
   |          |
adapters   composition <- cli/bootstrap

configuration -> composition/deployment
```

`domain` không import bất kỳ package nội bộ nào khác. `application` chỉ
import `domain` và port do chính application sở hữu. Adapter phụ thuộc ngược
vào port. Chỉ composition root được chọn concrete implementation.

## 4. Ranh giới và hợp đồng

### Domain

Domain sở hữu các value object bất biến: `Message`, `Checkpoint`,
`AnalysisPolicy`, `AnalysisResult`, `RenderedReport`, `DeliveryReceipt`,
`RunManifest`, `RunOutcome` và các error category nghiệp vụ.

Domain không chứa Telethon entity, aiohttp response, subprocess, filesystem
path cụ thể của provider hoặc JSON payload thô.

### Application

Application sở hữu các use case:

- `BootstrapCheckpoint`;
- `RunDigest`;
- `AnalyzeBatch`;
- `PublishReport`;
- `ProbeDelivery`;
- `RebaseCheckpoint`.

`RunDigest` là nơi duy nhất điều phối vòng đời:

```text
lock -> load checkpoint -> fetch -> analyze -> render -> persist
     -> publish -> commit checkpoint -> write final manifest
```

Không use case nào giữ mutable callback hoặc mutable run state giữa các lần
gọi.

### Runtime

Runtime chỉ quyết định khi nào gọi use case:

- `TriggeredRuntime`: chạy một lần;
- `RealtimeRuntime`: catch-up, listen, micro-batch, flush và shutdown;
- `DispatchPolicy`: immediate hoặc micro-batch;
- `RealtimeStateMachine`: kiểm soát transition hợp lệ.

Runtime không biết Codex, Telegram publisher, schema hoặc report Markdown.

### Adapters

Mỗi integration là một adapter độc lập:

- Telegram source;
- Codex hoặc LLM analyzer;
- Markdown renderer;
- filesystem report store;
- Telegram publisher;
- filesystem checkpoint/manifest repositories.

Adapter chuyển đổi model provider tại biên và không xuất class provider vào
application.

### Composition

Composition root đọc một `ProductionConfig`, resolve component qua registry
typed và tạo một `Application` hoàn chỉnh. CLI chỉ gọi operation đã được
compose; không tự tạo provider.

## 5. Design pattern

| Pattern | Phạm vi | Mục đích |
|---|---|---|
| Hexagonal Architecture | Toàn hệ thống | Giữ nghiệp vụ độc lập với provider |
| Strategy | Runtime, dispatch, analyzer | Chọn hành vi bằng config |
| Abstract Factory + Registry | Composition | Thêm component mà không sửa use case |
| Pipeline / Chain of Responsibility | Phân tích | Thêm, bỏ hoặc đổi thứ tự stage |
| Adapter | Telegram, LLM, filesystem | Cô lập SDK và giao thức ngoài |
| Repository | Checkpoint, manifest, report | Chuẩn hóa persistence |
| State Machine | Realtime runtime | Ngăn transition và shutdown sai |
| Policy Object | Retry, batching, validation | Tách rule thay đổi khỏi orchestration |
| Decorator | Metrics, retry, logging | Bổ sung cross-cutting behavior |

Không áp dụng pattern nếu nó chỉ tạo thêm lớp chuyển tiếp không có biến thể,
không bảo vệ invariant và không tạo extension point thực tế.

## 6. SOLID được thực thi

- **SRP:** tách fetch, analyze, render, persist, publish, checkpoint và
  scheduling thành capability riêng.
- **OCP:** thêm LLM/source/publisher bằng adapter + registry entry; thêm stage
  bằng pipeline stage registration.
- **LSP:** mọi implementation phải vượt cùng contract suite; không nhận kiểu
  rộng hơn rồi yêu cầu thuộc tính ngầm như `legacy_source`.
- **ISP:** port nhỏ theo capability; không có “god interface”.
- **DIP:** application chỉ phụ thuộc Protocol và domain value object; concrete
  dependency chỉ xuất hiện trong composition/adapters.

## 7. Configuration

Chỉ có một entrypoint production: `config/production.toml`. Include được dùng
để chia file theo trách nhiệm, không để duy trì schema legacy.

Config bundle gồm:

- `service`: mode, timezone, active days và lifecycle window;
- `runtime`: triggered/realtime/micro-batch;
- `components`: source, analyzer, renderer, store, publisher;
- `pipeline`: danh sách stage và stage policy;
- `providers`: cấu hình riêng của từng adapter;
- `rules`: rule catalog;
- `resilience`: timeout, retry và failure policy;
- `retention`: report/manifest retention.

Environment chỉ cung cấp secret hoặc giá trị phụ thuộc host. Loader phải báo
đúng field path, reject unknown key và tạo model bất biến.

## 8. Quality gates

Migration chỉ hoàn tất khi:

- không production module hoặc script nào import legacy core;
- không có `Any/object` tại public application/composition contract;
- type checker, formatter/linter, unit, contract, architecture, acceptance và
  deployment tests đều đạt;
- generated systemd unit khớp runbook và production invariants;
- triggered và realtime vượt production gate;
- GitNexus được re-index sau khi graph cuối cùng ổn định;
- README và handbook mô tả đúng cây thư mục, extension recipes, failure modes
  và runbook thực tế.

## 9. Chiến lược migration và rollback

Migration theo lát dọc, mỗi lát tạo trạng thái deployable. Format checkpoint
và manifest được giữ nguyên đến khi legacy đã xóa và production ổn định.

Mỗi production gate phải lưu:

- commit SHA và config bundle hash;
- service status và journal;
- checkpoint trước/sau;
- run manifest;
- report delivery receipt;
- lệnh rollback về commit và systemd unit trước đó.

Legacy chỉ bị xóa sau khi cả triggered và realtime đã chạy thành công bằng
object graph mới.
