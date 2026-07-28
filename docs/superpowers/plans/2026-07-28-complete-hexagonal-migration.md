# Migration hoàn toàn sang kiến trúc config-based — Kế hoạch triển khai

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chuyển toàn bộ production path sang composition root, runtime và ports mới; sau hai production gate xóa toàn bộ legacy core.

**Architecture:** Giữ format state/manifest và logic Codex hiện hữu, nhưng đưa chúng sau adapter boundary. `ApplicationFactory` sẽ tạo use case và runtime hoàn chỉnh; CLI/Bootstrap không tự tạo provider. Migration đi theo triggered trước, realtime sau, xóa legacy cuối cùng.

**Tech Stack:** Python 3.12+, asyncio, Telethon, aiohttp, jsonschema, systemd, pytest, GitNexus.

## Global Constraints

- Mọi code production mới phải đi qua `build_application`.
- Không commit checkpoint trước khi cả summary và document được gửi thành công.
- Không thay đổi schema `state.json` hoặc manifest đang deploy.
- Không log Telegram credential, Codex auth, nội dung message hay token.
- Trước mỗi edit symbol: chạy GitNexus impact; trước mỗi commit: detect_changes.
- Chỉ xóa legacy sau triggered và realtime production gate thành công.

---

### Task 1: Đóng băng hành vi legacy bằng characterization tests

**Files:**
- Modify: `tests/test_acceptance.py`
- Modify: `tests/test_operations.py`
- Create: `tests/architecture/test_no_legacy_production_path.py`

**Interfaces:**
- Consumes: fixture `messages_201.json`, format state/manifest hiện hữu.
- Produces: test gates cho accounting, delivery-first, manifest và import/runtime path.

- [ ] **Step 1: Bổ sung test parity cho triggered outcome**

Xác nhận một batch 201 messages vẫn giữ message ID, run ID, report, hai receipt và checkpoint sau migration.

- [ ] **Step 2: Bổ sung test parity khi delivery/commit lỗi**

Xác nhận document failure không commit; commit failure tạo `delivered_uncommitted` và retry đúng checkpoint cũ.

- [ ] **Step 3: Bổ sung test kiểm tra production wiring**

Test phải fail nếu `bootstrap.py` tạo `DigestPipeline`, `StateStore`, `CodexRunner` hoặc `TelegramPublisher` trực tiếp.

- [ ] **Step 4: Chạy tests characterization**

Run: `uv run pytest tests/test_acceptance.py tests/test_operations.py tests/architecture/test_no_legacy_production_path.py -v`

- [ ] **Step 5: Commit**

```bash
git add tests/test_acceptance.py tests/test_operations.py tests/architecture/test_no_legacy_production_path.py
git commit -m "test: freeze production migration invariants"
```

### Task 2: Hoàn thiện domain result và application ports

**Files:**
- Modify: `mti_digest/domain/models.py`
- Modify: `mti_digest/application/ports.py`
- Modify: `mti_digest/application/process_messages.py`
- Modify: `tests/application/test_port_contracts.py`
- Modify: `tests/application/test_process_messages.py`

**Interfaces:**
- Consumes: `Message`, `Checkpoint`, `DeliveryReceipt`, `AnalysisPolicy`.
- Produces: typed `AnalysisResult`, `RenderedReport`, `ReportStore`, `ReportPublisher`, `CheckpointStore` contracts.

- [ ] **Step 1: Viết test đỏ cho use case không nhận `object`/`Any`**

Kiểm tra analysis result, rendered report, receipt và checkpoint có model/Protocol rõ ràng.

- [ ] **Step 2: Đưa analysis/report result provider-neutral vào domain**

Không move schema/Codex detail vào domain; domain chỉ giữ values mà application cần.

- [ ] **Step 3: Tách port theo capability**

Khai báo `Analyzer.analyze(messages, policy)`, `ReportRenderer.render`, `ReportStore.write`, `ReportPublisher.publish(report, path)` và `CheckpointStore` với kiểu trả về cụ thể.

- [ ] **Step 4: Sửa `ProcessMessagesUseCase.execute` theo contract typed**

Giữ đúng thứ tự: sort → analyze → render → write → publish → commit; không catch-and-hide exception.

- [ ] **Step 5: Chạy application tests**

Run: `uv run pytest tests/application -v`

- [ ] **Step 6: Commit**

```bash
git add mti_digest/domain mti_digest/application tests/application
git commit -m "refactor: type application processing contracts"
```

### Task 3: Thay state wrapper bằng filesystem adapter đầy đủ

**Files:**
- Modify: `mti_digest/adapters/state/filesystem.py`
- Move logic from: `mti_digest/state.py`
- Modify: `mti_digest/composition/factory.py`
- Modify: `tests/contracts/test_filesystem_state_adapter.py`
- Modify: `tests/test_state.py`

**Interfaces:**
- Consumes: `CheckpointStore`, state directory.
- Produces: adapter tương thích byte-level logical format với `state.json` và manifests.

- [ ] **Step 1: Viết test mở state/manifest cũ bằng adapter mới**

Fixture phải dùng payload tương tự production: `last_processed_message_id`, `updated_at` và manifest status hiện có.

- [ ] **Step 2: Chuyển atomic write, lock, bootstrap, commit, manifest vào adapter**

Giữ tempfile → fsync file → replace → fsync parent; giữ distinction `StateDurabilityError`.

- [ ] **Step 3: Đổi factory tạo `FilesystemCheckpointStore(state_dir)` trực tiếp**

Xóa dependency `state: Any` và không bọc `StateStore` nữa.

- [ ] **Step 4: Chạy state/contract tests**

Run: `uv run pytest tests/test_state.py tests/contracts/test_filesystem_state_adapter.py -v`

- [ ] **Step 5: Commit**

```bash
git add mti_digest/adapters/state mti_digest/composition/factory.py tests/test_state.py tests/contracts/test_filesystem_state_adapter.py
git commit -m "refactor: make filesystem state a first-class adapter"
```

### Task 4: Đưa analysis, report và delivery sau adapter boundary

**Files:**
- Create: `mti_digest/adapters/analysis/codex.py`
- Create: `mti_digest/adapters/report/markdown.py`
- Create: `mti_digest/adapters/report/filesystem.py`
- Create: `mti_digest/adapters/publishing/telegram.py`
- Modify: `mti_digest/composition/factory.py`
- Modify: `tests/test_codex.py`, `tests/test_report.py`, `tests/test_publisher.py`

**Interfaces:**
- Consumes: `AppConfig`, `AnalysisPolicy`, domain messages/results.
- Produces: adapter implementations of application contracts without exposing legacy pipeline.

- [ ] **Step 1: Viết contract tests cho Codex adapter**

Kiểm tra chunk/extract/synthesize account every ID exactly once, validation failure không trả analysis result.

- [ ] **Step 2: Di chuyển orchestration Codex khỏi `DigestPipeline`**

Adapter dùng `CodexRunner`, `chunk_messages`, rules projection và trả analysis result typed.

- [ ] **Step 3: Viết report renderer/store adapters**

Renderer giữ Markdown/summary hiện tại; store ghi report path và retention cleanup theo config.

- [ ] **Step 4: Viết Telegram publisher adapter**

Adapter gọi summary trước document, chỉ trả receipt sau hai thao tác thành công, giữ retry/redaction hiện có.

- [ ] **Step 5: Chạy adapter tests**

Run: `uv run pytest tests/test_codex.py tests/test_report.py tests/test_publisher.py -v`

- [ ] **Step 6: Commit**

```bash
git add mti_digest/adapters mti_digest/composition/factory.py tests/test_codex.py tests/test_report.py tests/test_publisher.py
git commit -m "refactor: expose analysis and delivery adapters"
```

### Task 5: Biến composition root thành graph production hoàn chỉnh

**Files:**
- Modify: `mti_digest/composition/factory.py`
- Modify: `mti_digest/bootstrap.py`
- Modify: `mti_digest/cli.py`
- Modify: `tests/composition/test_bootstrap.py`
- Modify: `tests/composition/test_factory.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Consumes: settings, legacy config values, state/report directories.
- Produces: `Application` có `triggered_runtime`, `realtime_runtime`, bootstrap operation, delivery probe.

- [ ] **Step 1: Viết test đỏ: `Application` chứa use case và selected runtime**

Không cho phép bootstrap/CLI tự tạo source, analyzer, state hoặc publisher.

- [ ] **Step 2: Factory tạo `ProcessMessagesUseCase` và runtime**

Tạo dispatch policy từ `settings.service.realtime`; chọn runtime theo `settings.service.mode`.

- [ ] **Step 3: Rút bootstrap còn composition-only**

`run_triggered`/`run_realtime` nhận `Application` hoặc gọi `build_application`; không import legacy concrete provider.

- [ ] **Step 4: Đổi CLI load cả settings và config một lần cho run/realtime/bootstrap**

Giữ exit code, validate, status và command surface không đổi.

- [ ] **Step 5: Chạy composition/CLI tests**

Run: `uv run pytest tests/composition tests/test_cli.py -v`

- [ ] **Step 6: Commit**

```bash
git add mti_digest/bootstrap.py mti_digest/cli.py mti_digest/composition tests/composition tests/test_cli.py
git commit -m "refactor: make composition root own production graph"
```

### Task 5b: Tách lifecycle khỏi DigestPipeline thành DigestRunCoordinator

**Files:**
- Create: `mti_digest/application/run_coordinator.py`
- Modify: `mti_digest/application/process_messages.py`
- Create: `mti_digest/application/run_ports.py`
- Modify: `mti_digest/adapters/state/filesystem.py`
- Modify: `tests/application/test_run_coordinator.py`
- Modify: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `MessageSource`, `ProcessMessagesUseCase`, `CheckpointStore`, `ReportStore`, `RunManifestStore`, `RunLock`.
- Produces: lifecycle parity cho `started`, `no_new_messages`, `analyzed`, `rendered`, `summary_sent`, `delivered`, `committed`, `delivered_uncommitted`, `failed` và dry-run.

- [ ] **Step 1: Viết test đỏ cho lifecycle state machine**

Bao phủ empty batch, analyzer failure, report failure, summary-only delivery, document delivery, commit failure và successful commit.

- [ ] **Step 2: Tách `RunManifestStore` và `RunLock` khỏi `DigestPipeline`**

Giữ nguyên JSON fields, run ID, atomic write và error category; không đổi format state production.

- [ ] **Step 3: Đưa run coordinator gọi `ProcessMessagesUseCase`**

Coordinator giữ lock/checkpoint/manifest/cleanup; use case chỉ giữ ordering analyze → render → write → publish → commit.

- [ ] **Step 4: Chạy parity tests**

Run: `uv run pytest tests/application/test_run_coordinator.py tests/test_pipeline.py -v`

- [ ] **Step 5: Commit**

```bash
git add mti_digest/application mti_digest/adapters/state tests/application/test_run_coordinator.py tests/test_pipeline.py
git commit -m "refactor: extract digest run lifecycle coordinator"
```

### Task 6: Chuyển triggered production path và xác minh production gate

**Files:**
- Modify: `mti_digest/runtime/triggered.py`
- Modify: `mti_digest/bootstrap.py`
- Modify: `tests/runtime/test_triggered.py`
- Modify: `tests/test_acceptance.py`
- Modify: `docs/operations/RUNBOOK.md`

**Interfaces:**
- Consumes: selected triggered runtime, checkpoint adapter, use case.
- Produces: one-shot outcome tương thích và manifest/report/checkpoint hiện hữu.

- [ ] **Step 1: Viết test đỏ parity với `run --dry-run` và normal run**

Dry run render/write theo policy hiện hữu nhưng không publish/commit; normal run delivery-first.

- [ ] **Step 2: Hoàn thiện triggered runtime outcome/locking**

Giữ `already running` exit path, `no_new_messages`, manifest record và cleanup.

- [ ] **Step 3: Chạy focused + full suite**

Run: `uv run pytest tests/runtime/test_triggered.py tests/test_acceptance.py -v`

- [ ] **Step 4: Deploy và chạy một batch production**

Chạy `git push production master`, sau đó `sudo systemctl start mti-digest.service`; xác nhận journal có `run delivered`, status success và checkpoint tăng đúng.

- [ ] **Step 5: Commit verified gate evidence**

```bash
git add mti_digest/runtime/triggered.py mti_digest/bootstrap.py tests/runtime/test_triggered.py tests/test_acceptance.py docs/operations/RUNBOOK.md
git commit -m "refactor: run triggered digest through application core"
```

### Task 7: Chuyển realtime production path và xác minh production gate

**Files:**
- Modify: `mti_digest/runtime/realtime.py`
- Modify: `mti_digest/bootstrap.py`
- Modify: `tests/runtime/test_realtime.py`
- Modify: `tests/runtime/test_dispatch.py`
- Modify: `tests/deployment/test_systemd_compiler.py`
- Modify: `docs/operations/RUNBOOK.md`

**Interfaces:**
- Consumes: `RealtimeRuntime`, dispatch strategy, systemd compiled units.
- Produces: catch-up 07:00, listener start 08:00, flush 19:00 without legacy processor.

- [ ] **Step 1: Viết test đỏ cho realtime không dùng `PipelineProcessor`**

Test start/catch-up/listen/flush chỉ gọi `ProcessMessagesUseCase.execute`.

- [ ] **Step 2: Xóa bridge `PipelineProcessor` khỏi wiring realtime**

Factory inject processor mới vào `RealtimeRuntime`; adapter Telegram vẫn cung cấp `listen`.

- [ ] **Step 3: Giữ lịch deployment và kiểm chứng generated units**

Tests xác nhận overnight, realtime start/stop unit cùng timezone và active days từ config.

- [ ] **Step 4: Chạy realtime/deployment tests**

Run: `uv run pytest tests/runtime tests/deployment tests/test_operations.py -v`

- [ ] **Step 5: Deploy và xác minh realtime window**

Xác nhận overnight batch, morning catch-up, microbatch interval và graceful stop bằng journal/status trên production.

- [ ] **Step 6: Commit verified gate evidence**

```bash
git add mti_digest/runtime mti_digest/bootstrap.py tests/runtime tests/deployment tests/test_operations.py docs/operations/RUNBOOK.md
git commit -m "refactor: run realtime digest through application core"
```

### Task 8: Xóa legacy core và chứng minh không còn dependency

**Files:**
- Delete: `mti_digest/pipeline.py`
- Delete: `mti_digest/state.py`
- Delete: `mti_digest/source.py`
- Delete: `mti_digest/config.py`
- Delete: `mti_digest/report.py`
- Delete: `mti_digest/publisher.py`
- Delete: `mti_digest/chunking.py` nếu đã được adapter Codex sở hữu hoàn toàn
- Delete: `mti_digest/adapters/processing/pipeline.py`
- Modify: imports/tests/scripts bị ảnh hưởng
- Create: `tests/architecture/test_no_legacy_production_path.py`

**Interfaces:**
- Consumes: production gates Task 6 và 7 đã xanh.
- Produces: một kiến trúc duy nhất, không còn compatibility wrapper.

- [ ] **Step 1: Chạy GitNexus impact cho từng symbol/file legacy trước khi xóa**

Không xóa nếu source, script hay test production còn consumer chưa được migrate.

- [ ] **Step 2: Chuyển scripts sang composition/adapters mới**

`analyze_recent_mti.py`, `export_unread_mti.py`, `rebase_recent_mti.py`, readiness checker và setup session phải không import legacy core.

- [ ] **Step 3: Xóa legacy theo nhóm nhỏ và sửa tests tương ứng**

Sau mỗi nhóm chạy collection để phát hiện import còn sót.

- [ ] **Step 4: Thêm architecture regression test**

Test dùng AST/import scan để cấm `pipeline`, `state`, `source`, `config` legacy trong production paths; test không cấm history/docs.

- [ ] **Step 5: Chạy full suite và re-index GitNexus**

Run: `uv run pytest --ignore=tests/test_repository_scope.py`

Run: `node .gitnexus/run.cjs analyze`

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "refactor: remove legacy digest core"
```

### Task 9: Viết handbook bàn giao cuối cùng từ graph sau migration

**Files:**
- Modify: `README.md`, `docs/README.md`, `docs/RUNBOOK.md`, `docs/CONTRIBUTING.md`
- Create: `docs/onboarding/`, `docs/architecture/`, `docs/development/`, `docs/operations/`, `docs/reference/`
- Create: `tests/docs/test_traceability.py`

**Interfaces:**
- Consumes: GitNexus graph sau Task 8, config, CLI, tests, deployment artifacts.
- Produces: handbook tiếng Việt trace được toàn bộ source surface hiện hữu.

- [ ] **Step 1: Sinh inventory từ GitNexus và cây thư mục source**

Đối chiếu packages, entrypoint, scripts, config sections, systemd units và test areas với `reference/traceability.md`.

- [ ] **Step 2: Viết các chương architecture/onboarding/reference**

Mỗi chương nêu trách nhiệm, input/output, symbol/flow, invariant, failure mode, test và extension recipe.

- [ ] **Step 3: Viết runbook/contributing bằng tiếng Việt duy nhất**

Không giữ đoạn tiếng Anh song song; lệnh shell giữ nguyên, giải thích tiếng Việt.

- [ ] **Step 4: Viết test traceability/link integrity**

Test đảm bảo mọi package production và script có entry trong handbook, mọi link nội bộ tồn tại, không tài liệu nào gọi legacy đã xóa là runtime hiện tại.

- [ ] **Step 5: Chạy final verification**

Run: `uv run pytest --ignore=tests/test_repository_scope.py`

Run: `git diff --check`

Run: `node .gitnexus/run.cjs analyze`

- [ ] **Step 6: Commit và deploy docs**

```bash
git add README.md docs tests/docs
git commit -m "docs: add complete Vietnamese developer handbook"
git push production master
```
