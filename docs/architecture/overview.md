# Kiến trúc hệ thống

MTI dùng Ports & Adapters với một Composition Root. Nó tách chính sách nghiệp vụ (những gì phải đúng) khỏi hạ tầng (Telegram, Codex, filesystem, systemd), để thay provider hoặc chế độ chạy không buộc sửa `RunDigest`.

## Hướng phụ thuộc

```text
domain  ←  application  ←  composition  ←  cli / runtime
             ↑                 ↑
          ports          adapters + configuration

deployment ── đọc ProductionConfig, sinh systemd text; không gọi runtime
```

- `domain/` chỉ có value object bất biến và Protocol report; không import Telegram/Codex/filesystem.
- `application/` sở hữu `RunDigest`, `AnalysisPipeline`, stage và port Protocol; không chọn implementation cụ thể.
- `adapters/` hiện thực port cho Telegram, Codex, filesystem và Markdown.
- `composition/` là nơi duy nhất chọn adapter theo `ProductionConfig` và registry.
- `runtime/` tổ chức thời gian/lifecycle; nó gọi cùng `RunDigest` với cả triggered và realtime.
- `deployment/` biên dịch config đã validate thành unit systemd quyết định được.

Kiểm thử `tests/architecture/test_dependency_rules.py` và `tests/architecture/test_no_legacy_production_path.py` là hàng rào chống import ngược hoặc tái sinh legacy core.

## Object graph

`build_application()` tải `ProductionConfig`, tạo built-in `ComponentRegistry`, rồi `ApplicationFactory.create()` tạo `Application` bất biến.

```text
Application (chỉ lộ config + operation công khai)
 ├─ _source: TelegramMessageSource
 ├─ _analyzer: CodexAnalysisAdapter
 │   └─ AnalysisPipeline(RetryingAnalysisBackend(CodexCliAnalyzer))
 ├─ _renderer: MarkdownReportAdapter
 ├─ _repositories: FilesystemRepositories
 │   ├─ checkpoints: FilesystemCheckpointRepository
 │   └─ manifests: FilesystemRunManifestRepository
 ├─ _report_store_builder → FilesystemReportAdapter theo report directory của từng run
 ├─ _publisher_builder → TelegramReportPublisher (tạo cùng HTTP session)
 └─ _dispatch_policy_builder → ImmediateDispatchPolicy hoặc MicroBatchDispatchPolicy
```

`Application` chỉ lộ `config` cùng các operation có ý nghĩa nghiệp vụ: `bootstrap`, `run`, `realtime`, `probe`, `current_checkpoint`, `rebase`, `rebase_recent`, `unread_messages` và `analyze_recent`. Caller không được new hoặc đọc adapter/repository trực tiếp; composition vẫn là nguồn chọn implementation duy nhất. `report_dir` của một run được dùng đồng thời cho artifact và report store, nên không còn tình trạng ghi hai nơi.

## Luồng batch dùng chung

`RunDigest` là use case batch dùng chung cho batch qua CLI và batch 07:00 của chế độ realtime. Production hiện không cài timer triggered cũ; `mti-digest-overnight.service` gọi `python -m mti_digest run --config …`.

```text
timer → CLI run → Application.run → RunDigest.execute
  → lấy checkpoint + ghi pending manifest + lock run.lock
  → source.fetch_after(checkpoint), sắp ID tăng dần
  → chunk → Codex extract từng chunk → synthesize
  → render Markdown → lưu report
  → gửi Telegram summary và document
  → ghi manifest delivered → commit checkpoint → ghi manifest committed
```

Không có message mới vẫn ghi manifest `no_new_messages`. `--dry-run` vẫn fetch/analyze/render và ghi manifest `dry_run`, nhưng không publish cũng không commit checkpoint.

## Luồng realtime production

`config/service.toml` đặt `service.mode = "realtime"`. Đây là cấu hình production duy nhất. `SystemdCompiler` là nguồn duy nhất sinh sáu unit: listener, batch đêm, service dừng và ba timer điều phối. Không sửa hoặc thêm unit trực tiếp trong `/etc/systemd/system`; thay config/compiler, regenerate và deploy.

| Mốc theo `Asia/Ho_Chi_Minh`, ngày trong `active_days` | Unit/hành vi thực tế |
| --- | --- |
| 07:00 | `mti-digest-overnight.timer` chạy `mti-digest-overnight.service` với lệnh `run`: lấy toàn bộ backlog sau checkpoint thành một batch lớn. |
| 08:00 | `mti-digest-realtime-start.timer` khởi động `mti-digest-realtime.service`; `RealtimeRuntime.start()` catch-up thêm phần 07:00–08:00 trước khi `listen()`. |
| 08:00–19:00 | listener nhận tin. `dispatch_policy` quyết định gửi ngay hoặc tích luỹ; với `micro_batch`, flush theo `micro_batch_interval_minutes`. |
| 19:00 | `mti-digest-realtime-stop.timer` dừng listener. `shutdown()` flush batch còn lại, đóng listener, chuyển state `STOPPED`. |

Khi stream lỗi `OSError`, `SourceError` hoặc timeout, realtime chuyển lại `STARTUP_CATCH_UP`, chạy catch-up trước, rồi mới tạo listener mới. `discard_through(checkpoint)` loại message pending đã nằm trong catch-up để tránh gửi trùng. Chi tiết state chuyển ở `RealtimeStateMachine`: `STARTUP_CATCH_UP → MONITORING → FLUSHING → MONITORING`, và khi dừng `… → SHUTTING_DOWN → STOPPED`.

## SOLID và design pattern

| Pattern/nguyên lý | Nằm ở đâu | Vì sao dùng | Đánh đổi |
| --- | --- | --- | --- |
| Ports & Adapters / DIP | `application/ports.py`, `adapters/`, `composition/` | Use case chỉ phụ thuộc capability như `Analyzer`, `MessageSource`, `ReportPublisher`. | Cần contract test cho mỗi adapter. |
| Composition Root | `composition/application.py` | Tập trung mọi quyết định concrete và lifecycle HTTP/repository. | Composition có thể dài khi số provider tăng; giữ nó chỉ wiring. |
| Strategy | `runtime/dispatch.py`, registry | `ImmediateDispatchPolicy` và `MicroBatchDispatchPolicy` thay được qua config. | Không thêm `if mode` vào runtime. |
| Pipeline / Chain | `application/analysis_pipeline.py`, `stages.py` | Tách chunk, extract, validate, synthesize; artifact theo stage. | Thứ tự stage là contract cần test. |
| Repository | adapter state/report filesystem | Che giấu atomic write, lock, manifest layout. | Migration state phải có kế hoạch backup/rollback. |
| Adapter | Telegram/Codex/Markdown filesystem | Chuyển API/format bên ngoài thành port/domain. | Logic nghiệp vụ không được trôi vào adapter. |
| Decorator | `RetryingAnalysisBackend`, logging publisher | Gắn retry/logging ngoài transport, không sửa core policy. | Cần phân loại lỗi retryable rõ ràng. |
| State Machine | `runtime/state_machine.py` | Giới hạn lifecycle realtime hợp lệ, đảm bảo flush/close. | Mỗi transition mới phải có test invalid transition. |
| Factory/Registry | `ComponentRegistry`, `create_builtin_registry` | Thêm component bằng register/builder, không sửa consumer. | Tên config là public contract cần validation. |
| Policy object | `AnalysisPolicy`, `BatchWindow`, `ProductionConfig` | Biến rule, batch, schedule thành dữ liệu bất biến có thể audit. | Không nhét hành vi hạ tầng vào policy. |

Đánh giá SOLID hiện tại: SRP rõ ở domain/application/adapter/runtime; OCP có extension qua registry và port; LSP được bảo vệ bằng contract tests; ISP dùng port hẹp; DIP giữ core không import adapter. Đây là ràng buộc có kiểm thử, không chỉ là quy ước. Khi một thay đổi buộc `RunDigest` biết tên provider hoặc schema Telegram/Codex, nó vi phạm kiến trúc.
