# Thiết kế migration hoàn toàn sang kiến trúc config-based

## Mục tiêu

Loại bỏ kiến trúc chuyển tiếp đang chạy production và chỉ giữ một đường thực thi:

```text
CLI → load_settings + load_config → build_application → runtime được chọn từ config
    → ProcessMessagesUseCase → application ports → adapter hạ tầng
```

Sau migration, cấu hình `config/production.toml` và rule bundle của nó là nguồn
chân lý duy nhất cho topology runtime; không còn đường production nào tự tạo
provider hoặc gọi core cũ trực tiếp.

## Bằng chứng về trạng thái hiện tại

Các thành phần kiến trúc mới đã tồn tại: `configuration/`, `domain/`,
`application/`, `composition/`, `adapters/`, `runtime/`, `deployment/`.
Tuy nhiên `bootstrap.run_triggered` và `bootstrap.run_realtime` vẫn tự tạo
`DigestPipeline`, `StateStore`, `CodexRunner` và `TelegramPublisher`.
`TelegramMessageSource` chứa `legacy_source`; `PipelineProcessor` gọi lại
`DigestPipeline.run`. Vì vậy registry/factory hiện chưa là composition root của
luồng production.

## Ràng buộc không thay đổi

1. Telegram nguồn luôn read-only.
2. Một message chỉ được checkpoint sau khi summary **và** Markdown report đã
   được gửi thành công.
3. Ghi checkpoint là atomic, monotonic và không được lùi.
4. Lỗi sau delivery nhưng trước checkpoint phải giữ bằng chứng
   `delivered_uncommitted`; retry có thể gửi trùng nhưng không được mất dữ liệu.
5. Codex chỉ nhận input/rules projection/schema/prompt trong run directory
   riêng; không nhận credential, checkout hay state.
6. Đổi config chỉ có hiệu lực sau deploy/batch tiếp theo, không thay đổi object
   graph đang chạy.
7. Triggered và realtime phải giữ lịch production hiện hữu.

## Kiến trúc đích

### Domain

`domain/` chỉ chứa giá trị provider-neutral: `Message`, `Checkpoint`,
`DeliveryReceipt`, `AnalysisPolicy` và các result model cần thiết. Không import
Telegram, Codex, filesystem, systemd hoặc config parser.

### Application

`application/ports.py` là hợp đồng capability-focused. `ProcessMessagesUseCase`
sở hữu transaction logic: sort message → analyze → render → persist report →
publish → commit checkpoint. Các cổng phải được mở rộng để biểu diễn rõ analysis,
report persistence và delivery receipt, thay vì dùng `object`/`Any` trong luồng
đích.

### Adapters

- Telegram source adapter chuyển Telethon message sang domain `Message` và cung
  cấp `fetch_after`/`listen`; không giữ `legacy_source`.
- Filesystem state adapter chịu trách nhiệm checkpoint, manifest và atomic write;
  không bọc `StateStore` legacy.
- Codex analyzer adapter bọc `CodexRunner`, tạo `AnalysisPolicy` projection,
  chunk/extract/synthesize và trả domain analysis result đã validate.
- Report/publisher adapters render Markdown, ghi report và gửi Telegram. Delivery
  receipt chỉ được tạo sau cả hai Telegram output thành công.

### Composition

`build_application` là composition root duy nhất. Factory/registry tạo đúng
source/analyzer/publisher/state/report adapters từ `ApplicationSettings` và
`AppConfig`, sau đó tạo `ProcessMessagesUseCase`, `TriggeredRuntime` hoặc
`RealtimeRuntime`. Bootstrap không được tự new provider concrete.

### Runtime và deployment

`TriggeredRuntime` fetch sau checkpoint và gọi use case một lần. `RealtimeRuntime`
giữ catch-up trước listen, dispatch policy immediate/micro-batch, periodic flush
và state machine. `SystemdCompiler` tiếp tục biên dịch đúng unit từ settings;
runtime không đọc lịch trực tiếp ngoài config đã validate.

## Kế hoạch migration theo lát dọc

1. Hoàn thiện typed application ports và result model; thêm contract tests.
2. Thay filesystem wrapper bằng adapter state đầy đủ nhưng giữ nguyên format state
   và manifest trên production để không cần re-bootstrap.
3. Tách logic `DigestPipeline` thành Codex analysis, render/write report và
   publish adapters; test parity với acceptance fixture hiện có.
4. Đổi `ApplicationFactory` để tạo use case/runtime hoàn chỉnh và đổi
   `bootstrap`/CLI chỉ gọi object graph này.
5. Chạy triggered path qua kiến trúc mới, kiểm chứng checkpoint/delivery/manifest
   tương thích bằng test + một batch production.
6. Chuyển realtime path sang cùng use case, kiểm chứng catch-up/microbatch/flush
   bằng test + cửa sổ runtime production.
7. Chỉ sau hai gate production thành công mới xóa `DigestPipeline`, `StateStore`,
   `TelegramSource`, các config/model legacy, `PipelineProcessor` và test cũ.

Mỗi lát dọc phải có commit riêng, full test, GitNexus impact/detect-changes và
không thay đổi state format nếu chưa có migration/rollback được kiểm chứng.

## Thiết kế pattern đích

| Pattern | Vai trò sau migration | Lợi ích |
| --- | --- | --- |
| Hexagonal / Ports and Adapters | Application phụ thuộc contract, adapter phụ thuộc application. | Thay Telegram/Codex/filesystem không sửa use case. |
| Dependency Injection | Composition root tạo dependency graph. | Không có concrete provider ẩn trong runtime/bootstrap. |
| Registry + Factory | Config chọn key, registry resolve builder, factory tạo graph. | Thêm provider bằng adapter + register + config. |
| Strategy | Triggered/realtime và immediate/micro-batch dispatch. | Thêm mode/policy không làm phình use case. |
| State Machine | Lifecycle realtime. | Transition hợp lệ, flush/shutdown có thể test được. |
| Transactional durability / at-least-once | Delivery trước checkpoint và manifest lưu bằng chứng. | Ưu tiên không mất message hơn tránh duplicate. |
| Anti-corruption layer | Telegram và Codex output được normalize/validate ở adapter boundary. | Dữ liệu provider không làm rò rỉ vào domain. |

## Tiêu chí hoàn thành

1. Không còn import hoặc runtime call nào tới `DigestPipeline`, `StateStore`,
   `TelegramSource`, `PipelineProcessor` hoặc legacy config/model trong production
   path.
2. `build_application` tạo toàn bộ graph production; CLI chỉ load config và gọi
   graph đó.
3. Contract, runtime, acceptance và deployment tests xanh; test repository scope
   xác nhận không còn legacy production symbol.
4. Triggered batch và realtime window production chạy thành công với checkpoint
   liên tục từ state hiện hữu.
5. Documentation set cuối mô tả đúng kiến trúc đích duy nhất và trace mọi package,
   command, config section, script, state artifact và test area về source thực tế.

## Rollback

Không rollback bằng checkpoint cũ. Trước khi chuyển từng mode, giữ commit/tag
runtime trước đó; nếu deploy lỗi, checkout commit đó rồi `deploy.sh sync` trong
khi giữ nguyên `/var/lib/mti-digest` state. Chỉ xóa legacy sau khi cả triggered
và realtime đã vượt qua production gate.
