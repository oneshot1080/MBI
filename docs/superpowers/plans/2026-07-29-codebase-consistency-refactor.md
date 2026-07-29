# Kế hoạch chuẩn hóa codebase và hoàn tất SOLID migration

> **Trạng thái: lịch sử, đã hoàn tất/thay thế.** File này lưu kế hoạch tại thời điểm refactor; không dùng để vận hành, lấy path production hoặc suy ra trạng thái code hiện tại. Dùng `docs/README.md` và handbook active thay thế.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> `superpowers:subagent-driven-development` hoặc
> `superpowers:executing-plans` để thực hiện tuần tự. Dùng
> `superpowers:test-driven-development` cho từng thay đổi hành vi và
> `superpowers:verification-before-completion` trước mỗi production gate.

**Goal:** Đưa repository về một kiến trúc config-based duy nhất, typed,
tuân thủ SOLID, dễ đọc từ abstraction cấp cao và có extension recipe ổn định
cho provider, rule, pipeline stage, runtime mode và deployment.

**Architecture:** Domain/application độc lập provider; runtime chỉ scheduling;
adapter triển khai port; composition root sở hữu toàn bộ object graph; một
config bundle validated là nguồn sự thật cho runtime và systemd.

**Tech Stack:** Python 3.12+, asyncio, Telethon, aiohttp, jsonschema, systemd,
pytest, Ruff, mypy hoặc Pyright, GitNexus.

## Nguyên tắc thực thi

- Làm từng task theo thứ tự; không xóa compatibility code trước production
  gate tương ứng.
- Viết test đỏ trước khi sửa hành vi.
- Không thay đổi format `state.json` và manifest trong đợt migration này.
- Không commit checkpoint nếu analysis, render, persistence hoặc một phần
  delivery thất bại.
- Không trộn refactor cấu trúc với thay đổi rule nghiệp vụ trong cùng commit.
- Không sửa `AGENTS.md`, `CLAUDE.md` và `.test-tmp/` đang là thay đổi cục bộ
  ngoài phạm vi.
- Trước khi sửa/xóa symbol dùng chung, chạy impact analysis; sau mỗi lát dọc
  re-index GitNexus và so sánh process graph.

---

## Phase 0 — Lập baseline và dựng hàng rào chất lượng

### Task 1: Chụp baseline có thể tái lập

**Files:**

- Create: `docs/reference/refactor-baseline.md`
- Modify: `tests/test_acceptance.py`
- Modify: `tests/test_operations.py`
- Create: `tests/architecture/test_dependency_rules.py`

**Steps:**

- [ ] Ghi commit SHA, Python/dependency versions, config bundle hash, generated
  systemd units, state/manifest schema và tất cả entrypoint production.
- [ ] Thêm characterization tests cho: empty batch, 201-message batch,
  analyzer failure, invalid LLM accounting, summary success/document failure,
  delivery success/commit failure và successful commit.
- [ ] Ghi rõ output nào được phép thay đổi và output nào là production
  invariant.
- [ ] Chạy:

```bash
uv run pytest tests/test_acceptance.py tests/test_operations.py -v
```

- [ ] Commit:

```bash
git add docs/reference/refactor-baseline.md tests/test_acceptance.py tests/test_operations.py tests/architecture/test_dependency_rules.py
git commit -m "test: establish architecture refactor baseline"
```

**Done when:** baseline chạy lặp lại được và mọi invariant quan trọng đều có
test thất bại khi cố tình vi phạm.

### Task 2: Thiết lập formatter, lint và type-check

**Files:**

- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Create: `tests/architecture/test_public_contract_types.py`
- Modify: CI hoặc validation script hiện có

**Steps:**

- [ ] Thêm Ruff với import sorting, complexity, unused code và lỗi async cơ
  bản; cấu hình rõ exception cho test.
- [ ] Thêm mypy strict theo từng package hoặc Pyright strict; bắt đầu từ
  `domain`, `application`, `configuration`, `composition`.
- [ ] Thêm test cấm `Any`/`object` trong public port, application component và
  factory return type.
- [ ] Đặt complexity budget: hàm tối đa 15 cyclomatic complexity, module
  production nên nhỏ hơn 300 dòng; ngoại lệ phải có giải thích.
- [ ] Chạy:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy mti_digest/domain mti_digest/application mti_digest/configuration mti_digest/composition
uv run pytest tests/architecture -v
```

- [ ] Commit:

```bash
git add pyproject.toml uv.lock tests/architecture
git commit -m "build: add repository quality gates"
```

**Done when:** code mới không thể thêm dependency sai tầng hoặc contract
không typed mà vẫn qua CI.

---

## Phase 1 — Một domain model và một bộ port

### Task 3: Loại bỏ domain model facade

**Files:**

- Modify: `mti_digest/domain/models.py`
- Split from: `mti_digest/models.py`
- Modify: imports trong `mti_digest/application/`, `mti_digest/runtime/`
- Create: `tests/domain/test_models.py`

**Steps:**

- [ ] Viết test cho immutable `Message`, `Checkpoint`, `AnalysisPolicy`,
  `AnalysisResult`, `RenderedReport`, `DeliveryReceipt`, `RunManifest` và
  `RunOutcome`.
- [ ] Chuyển model provider-neutral vào `domain`; không alias
  `Message = MessageRecord`.
- [ ] Tạo explicit constructor/mapper tại adapter boundary cho model legacy
  còn tạm tồn tại.
- [ ] Cấm domain import bất kỳ module `mti_digest.*` ngoài domain.
- [ ] Chạy:

```bash
uv run pytest tests/domain tests/architecture/test_dependency_rules.py -v
uv run mypy mti_digest/domain
```

- [ ] Commit:

```bash
git add mti_digest/domain mti_digest/application mti_digest/runtime tests/domain tests/architecture
git commit -m "refactor: make domain models self-contained"
```

**Done when:** xóa `mti_digest.models` khỏi import graph domain/application
không làm thay đổi hành vi.

### Task 4: Hợp nhất application ports

**Files:**

- Modify: `mti_digest/application/ports.py`
- Delete after migration: `mti_digest/application/run_ports.py`
- Modify: `mti_digest/application/process_messages.py`
- Modify: `mti_digest/application/run_coordinator.py`
- Create: `tests/application/test_port_contracts.py`

**Steps:**

- [ ] Chốt một port cho mỗi capability:
  `MessageSource`, `RealtimeMessageSource`, `Analyzer`,
  `ReportRenderer`, `ReportStore`, `ReportPublisher`,
  `CheckpointRepository`, `RunManifestRepository`, `RunLock`.
- [ ] Thay `Callable[[int], Any]`, `object` path và duck-typed processor bằng
  Protocol/model cụ thể.
- [ ] Tách `ArtifactPath` hoặc dùng `Path` nhất quán cho report store/publisher.
- [ ] Chuyển contract test thành suite dùng lại cho mọi implementation.
- [ ] Xóa `run_ports.py` sau khi không còn consumer.
- [ ] Chạy:

```bash
uv run pytest tests/application/test_port_contracts.py tests/application -v
uv run mypy mti_digest/application
```

- [ ] Commit:

```bash
git add -A mti_digest/application tests/application
git commit -m "refactor: unify application capability ports"
```

**Done when:** không còn port trùng lặp, callback mơ hồ hoặc dependency
ngầm dựa vào duck typing.

### Task 5: Hợp nhất processing và run lifecycle

**Files:**

- Refactor: `mti_digest/application/digest_processor.py`
- Refactor: `mti_digest/application/process_messages.py`
- Refactor: `mti_digest/application/run_coordinator.py`
- Create: `mti_digest/application/run_digest.py`
- Modify: `tests/application/test_process_messages.py`
- Modify: `tests/application/test_run_coordinator.py`

**Steps:**

- [ ] Viết test chứng minh một operation stateless có thể chạy tuần tự hoặc
  đồng thời mà không chia sẻ `_messages`, `_run_id` hay callback mutable.
- [ ] Chọn một use case công khai `RunDigest`; gộp hoặc chuyển
  `DigestProcessor` thành các service nhỏ nội bộ.
- [ ] Chỉ một nơi tạo `run_id`, manifest transition và checkpoint commit.
- [ ] Mô hình hóa lifecycle bằng typed result/event thay vì gán
  `processor.on_delivered`.
- [ ] Giữ đúng thứ tự:
  fetch → analyze → render → store → publish → checkpoint commit.
- [ ] Chạy:

```bash
uv run pytest tests/application tests/test_acceptance.py -v
```

- [ ] Commit:

```bash
git add mti_digest/application tests/application tests/test_acceptance.py
git commit -m "refactor: centralize digest run lifecycle"
```

**Done when:** production chỉ có một orchestration path và một lifecycle owner.

---

## Phase 2 — Config và composition là nguồn sự thật duy nhất

### Task 6: Hợp nhất config schema

**Files:**

- Modify: `config/production.toml`
- Replace/split: `config/mti_digest_rules.toml`
- Modify: `mti_digest/configuration/models.py`
- Refactor: `mti_digest/configuration/loader.py`
- Delete after migration: `mti_digest/config.py`
- Modify: `tests/test_configuration.py`, `tests/test_config.py`

**Steps:**

- [ ] Thiết kế schema version kế tiếp chứa `service`, `runtime`,
  `components`, `pipeline`, `providers`, `rules`, `resilience` và
  `retention`.
- [ ] Cho phép include file theo trách nhiệm nhưng merge thành đúng một
  immutable `ProductionConfig`.
- [ ] Environment interpolation chỉ cho allowlist field secret/host-specific.
- [ ] Reject unknown key, duplicate rule ID, invalid component name, lịch
  chồng chéo và interval không hợp lệ với field path đầy đủ.
- [ ] Viết converter một lần từ config hiện tại; không duy trì loader legacy.
- [ ] Xóa yêu cầu “exactly one legacy rule document”.
- [ ] Chạy:

```bash
uv run pytest tests/test_configuration.py tests/test_config.py -v
python -m mti_digest validate --config config/production.toml
```

- [ ] Commit:

```bash
git add config mti_digest/configuration mti_digest/config.py tests/test_configuration.py tests/test_config.py
git commit -m "refactor: make production config the single source of truth"
```

**Done when:** mọi command, script và deployment compiler nhận cùng một
`ProductionConfig`; `mti_digest.config` không còn tồn tại.

### Task 7: Tạo composition root typed

**Files:**

- Refactor: `mti_digest/composition/registry.py`
- Refactor: `mti_digest/composition/factory.py`
- Create: `mti_digest/composition/application.py`
- Modify: `tests/composition/test_factory.py`
- Modify: `tests/composition/test_bootstrap.py`

**Steps:**

- [ ] Định nghĩa builder Protocol riêng cho source, analyzer, renderer,
  publisher, repository và dispatch policy.
- [ ] Thay `BuilderRegistry[object]` và `ApplicationComponents.object` bằng
  generic/Protocol cụ thể.
- [ ] Factory trả một immutable `Application` chứa operation công khai:
  bootstrap, run, realtime, probe và rebase.
- [ ] Đăng ký built-in component ở một file duy nhất; không import-time global
  mutation.
- [ ] Thêm test thay Codex bằng fake analyzer chỉ qua config + registry.
- [ ] Chạy:

```bash
uv run pytest tests/composition -v
uv run mypy mti_digest/composition
```

- [ ] Commit:

```bash
git add mti_digest/composition tests/composition
git commit -m "refactor: build a typed production composition root"
```

**Done when:** chỉ composition root biết concrete adapter và thêm provider
không yêu cầu sửa application/runtime.

### Task 8: Rút gọn CLI và bootstrap

**Files:**

- Refactor: `mti_digest/cli.py`
- Refactor: `mti_digest/bootstrap.py`
- Create: `mti_digest/cli/commands.py` nếu cần tách module
- Modify: `tests/test_cli.py`

**Steps:**

- [ ] Tách parse/dispatch, validation, status rendering và Codex readiness
  thành command handler riêng.
- [ ] CLI load config đúng một lần rồi gọi operation trên `Application`.
- [ ] Xóa hard-coded production path khỏi bootstrap; path do CLI hoặc
  deployment truyền rõ ràng.
- [ ] Probe delivery đi qua `ReportPublisher` port, không gọi
  `send_summary`/`send_document` concrete method.
- [ ] Giữ nguyên exit-code contract và secret redaction.
- [ ] Chạy:

```bash
uv run pytest tests/test_cli.py tests/composition -v
```

- [ ] Commit:

```bash
git add mti_digest/cli.py mti_digest/cli mti_digest/bootstrap.py tests/test_cli.py
git commit -m "refactor: make cli a thin application entrypoint"
```

**Done when:** CLI/bootstrap không import provider hoặc legacy implementation.

---

## Phase 3 — Adapter thực sự độc lập và pipeline mở rộng được

### Task 9: Thay Telegram source wrapper bằng adapter đầy đủ

**Files:**

- Refactor: `mti_digest/adapters/source/telegram.py`
- Move required logic from: `mti_digest/source.py`
- Modify: `tests/contracts/test_telegram_source_adapter.py`
- Modify: `tests/test_source.py`

**Steps:**

- [ ] Viết contract tests cho pagination, normalization, catch-up-before-listen,
  reconnect, duplicate event và checkpoint ordering.
- [ ] Chuyển Telethon client/session/entity mapping vào adapter.
- [ ] Xóa field `legacy_source`, inheritance và import `mti_digest.source`.
- [ ] Map Telethon message thành domain `Message` tại boundary.
- [ ] Chạy:

```bash
uv run pytest tests/contracts/test_telegram_source_adapter.py tests/test_source.py -v
```

- [ ] Commit:

```bash
git add mti_digest/adapters/source tests/contracts/test_telegram_source_adapter.py tests/test_source.py
git commit -m "refactor: make telegram source a standalone adapter"
```

**Done when:** source adapter không chứa legacy bridge và vượt reusable source
contract suite.

### Task 10: Tạo analyzer pipeline và LLM adapter contract

**Files:**

- Create: `mti_digest/application/analysis_pipeline.py`
- Create: `mti_digest/application/stages.py`
- Refactor: `mti_digest/adapters/analysis/codex.py`
- Move required logic from: `mti_digest/codex.py`, `mti_digest/chunking.py`,
  `mti_digest/validation.py`
- Create: `tests/contracts/test_analyzer_contract.py`
- Create: `tests/application/test_analysis_pipeline.py`

**Steps:**

- [ ] Tạo `AnalysisStage` Protocol với typed input/output và deterministic
  stage ID.
- [ ] Tách built-in stages: sanitize/project evidence, chunk, extract,
  validate accounting, synthesize và final validation.
- [ ] Dùng Pipeline/Chain of Responsibility; thứ tự stage đến từ validated
  config.
- [ ] `CodexAnalyzer` chỉ chịu trách nhiệm gọi CLI/process và map JSON contract;
  retry/timeout nằm trong policy/decorator.
- [ ] Mỗi stage ghi artifact vào namespace riêng, không thể overwrite input của
  stage khác.
- [ ] Contract bắt buộc account every message exactly once và reject
  unreadable-input markers.
- [ ] Chạy:

```bash
uv run pytest tests/contracts/test_analyzer_contract.py tests/application/test_analysis_pipeline.py tests/test_codex.py tests/test_validation.py -v
```

- [ ] Commit:

```bash
git add mti_digest/application mti_digest/adapters/analysis mti_digest/codex.py mti_digest/chunking.py mti_digest/validation.py tests
git commit -m "refactor: introduce extensible analysis pipeline"
```

**Done when:** thêm LLM mới chỉ cần adapter, config schema fragment, registry
entry và contract tests; không sửa `RunDigest`.

### Task 11: Tách report, storage và publisher

**Files:**

- Refactor: `mti_digest/adapters/report/markdown.py`
- Refactor: `mti_digest/adapters/report/filesystem.py`
- Refactor: `mti_digest/adapters/publishing/telegram.py`
- Move required logic from: `mti_digest/report.py`, `mti_digest/publisher.py`
- Create: `tests/contracts/test_report_renderer_contract.py`
- Create: `tests/contracts/test_publisher_contract.py`

**Steps:**

- [ ] Renderer nhận domain analysis + report context typed và trả
  `RenderedReport`.
- [ ] Store nhận report và trả `Path`; retention là policy riêng.
- [ ] Publisher chỉ trả receipt sau khi summary và document đều thành công.
- [ ] Áp Decorator cho retry, structured logging và metrics; không log secret
  hoặc raw message.
- [ ] Xóa inheritance từ `TelegramPublisher` và import legacy report.
- [ ] Chạy:

```bash
uv run pytest tests/contracts/test_report_renderer_contract.py tests/contracts/test_publisher_contract.py tests/test_report.py tests/test_publisher.py -v
```

- [ ] Commit:

```bash
git add mti_digest/adapters/report mti_digest/adapters/publishing tests/contracts tests/test_report.py tests/test_publisher.py
git commit -m "refactor: isolate report and publishing adapters"
```

**Done when:** report format, storage và transport thay đổi độc lập.

### Task 12: Hoàn thiện repositories

**Files:**

- Refactor: `mti_digest/adapters/state/filesystem.py`
- Split: `mti_digest/adapters/state/checkpoint.py`
- Split: `mti_digest/adapters/state/manifest.py`
- Move remaining logic from: `mti_digest/state.py`
- Modify: `tests/contracts/test_filesystem_state_adapter.py`

**Steps:**

- [ ] Tách `CheckpointRepository` và `RunManifestRepository` theo ISP.
- [ ] Chuyển `RunManifest` sang domain; adapter chỉ serialize/deserialize.
- [ ] Giữ atomic write: temp → fsync → replace → fsync parent.
- [ ] Thêm compatibility fixtures đọc state/manifest production cũ.
- [ ] Thêm test monotonic checkpoint, durability uncertainty và concurrent
  bootstrap/commit.
- [ ] Chạy:

```bash
uv run pytest tests/contracts/test_filesystem_state_adapter.py tests/test_state.py -v
```

- [ ] Commit:

```bash
git add mti_digest/adapters/state tests/contracts/test_filesystem_state_adapter.py tests/test_state.py
git commit -m "refactor: split checkpoint and manifest repositories"
```

**Done when:** persistence tuân thủ ISP, domain model và format production cũ.

---

## Phase 4 — Runtime và deployment nhất quán

### Task 13: Dùng chung một use case cho triggered và realtime

**Files:**

- Refactor: `mti_digest/runtime/triggered.py`
- Refactor: `mti_digest/runtime/realtime.py`
- Refactor: `mti_digest/runtime/dispatch.py`
- Modify: `tests/runtime/test_triggered.py`
- Modify: `tests/runtime/test_realtime.py`
- Modify: `tests/runtime/test_dispatch.py`

**Steps:**

- [ ] Cả hai runtime chỉ gọi `RunDigest`/`ProcessBatch` port chuẩn.
- [ ] Realtime giữ state machine và operation lock nhưng không inspect
  implementation của dispatch policy.
- [ ] Thay `getattr(policy, "interval")` bằng explicit scheduling contract.
- [ ] Test đầy đủ lịch: batch 07:00, catch-up 07:00–08:00, monitoring
  08:00–19:00, micro-batch interval và stop 19:00.
- [ ] Test cancellation, reconnect, flush failure và restart catch-up.
- [ ] Chạy:

```bash
uv run pytest tests/runtime -v
```

- [ ] Commit:

```bash
git add mti_digest/runtime tests/runtime
git commit -m "refactor: unify triggered and realtime runtimes"
```

**Done when:** runtime khác nhau ở scheduling/dispatch, không khác application
pipeline.

### Task 14: Đồng bộ deployment compiler, checked-in units và runbook

**Files:**

- Refactor: `mti_digest/deployment/systemd_compiler.py`
- Modify: `systemd/*.service`, `systemd/*.timer`
- Modify: `docs/RUNBOOK.md`
- Modify: `tests/deployment/test_systemd_compiler.py`
- Modify: `tests/test_operations.py`

**Steps:**

- [ ] Đưa runtime paths, `CODEX_HOME`, user/group, timeout và hardening settings
  vào typed deployment config/constants có một owner.
- [ ] Dùng `/var/lib/mti-digest/codex-runtime` hoặc giá trị config đã xác nhận,
  không sinh lại plugin-contaminated home cũ.
- [ ] Thêm golden tests: compiler output phải byte-equivalent với checked-in
  unit hoặc checked-in unit được sinh tự động.
- [ ] Kiểm tra calendar từ timezone/active days, không chỉ ghép hour range
  đơn giản nếu interval cần nhiều trigger.
- [ ] Runbook lấy command/path từ generated artifacts và có drift test.
- [ ] Chạy:

```bash
uv run pytest tests/deployment tests/test_operations.py -v
python -m mti_digest compile-deployment --config config/production.toml --output-dir .test-tmp/generated-systemd
```

- [ ] Commit:

```bash
git add mti_digest/deployment systemd docs/RUNBOOK.md tests/deployment tests/test_operations.py
git commit -m "fix: keep deployment artifacts synchronized"
```

**Done when:** fresh deployment không thể vô tình khôi phục `CODEX_HOME` hoặc
lịch chạy cũ.

### Task 15: Migrate toàn bộ operational scripts

**Files:**

- Refactor: `scripts/analyze_recent_mti.py`
- Refactor: `scripts/export_unread_mti.py`
- Refactor: `scripts/rebase_recent_mti.py`
- Refactor: `scripts/check_production_readiness.py`
- Refactor: `scripts/setup_telegram_session.py`
- Create/modify: `tests/scripts/`

**Steps:**

- [ ] Mọi script load cùng `ProductionConfig` và resolve component qua
  composition/application service thích hợp.
- [ ] Không script nào import `mti_digest.config`, `source`, `codex`,
  `publisher`, `report`, `state` hoặc `pipeline`.
- [ ] Recent-analysis dùng artifact namespace giống production, không ghi đè
  chunk/synthesis input.
- [ ] Viết smoke tests với fake adapters; script không truy cập network.
- [ ] Chạy:

```bash
uv run pytest tests/scripts -v
uv run ruff check scripts
```

- [ ] Commit:

```bash
git add scripts tests/scripts
git commit -m "refactor: migrate operational scripts to application services"
```

**Done when:** scripts là client của application core, không phải production
path thứ hai.

---

## Phase 5 — Production gates và xóa legacy

### Task 16: Triggered production gate

**Preconditions:** Tasks 1–15 xanh; config/state backup đã xác nhận.

**Steps:**

- [ ] Deploy commit candidate với cùng production config và state directory.
- [ ] Chạy validation, Codex auth probe và Telegram delivery probe.
- [ ] Chụp checkpoint trước run.
- [ ] Trigger một batch thật; xác nhận journal `run delivered`, manifest
  `committed`, hai delivery receipt và checkpoint đúng message ID cao nhất.
- [ ] Restart/chạy lại để xác nhận no duplicate và no skipped messages.
- [ ] Lưu evidence trong `docs/operations/evidence/` nhưng không commit secret
  hoặc raw Telegram content.
- [ ] Nếu fail: rollback code/systemd về SHA baseline, giữ nguyên state và
  không rebase checkpoint.

**Done when:** ít nhất hai triggered runs liên tiếp thành công, gồm một run có
message và một no-op/retry-safe run.

### Task 17: Realtime production gate

**Preconditions:** Triggered gate xanh.

**Steps:**

- [ ] Bật realtime mode bằng config, compile/deploy units.
- [ ] Xác nhận catch-up trước listener, micro-batch theo interval config,
  flush trước shutdown và restart không mất message.
- [ ] Xác nhận schedule thực tế: overnight batch 07:00, morning batch
  07:00–08:00, monitoring 08:00–19:00, stop sau 19:00.
- [ ] Theo dõi ít nhất một lifecycle window đầy đủ hoặc chạy controlled clock
  test tương đương trước khi chờ cửa sổ thật.
- [ ] Nếu fail: chuyển config về triggered, deploy generated units baseline và
  giữ checkpoint hiện tại nếu manifest đã committed.

**Done when:** realtime window hoàn chỉnh không skip/duplicate và shutdown
graceful.

### Task 18: Xóa legacy core

**Files:**

- Delete: `mti_digest/models.py`
- Delete: `mti_digest/config.py`
- Delete: `mti_digest/pipeline.py`
- Delete: `mti_digest/source.py`
- Delete: `mti_digest/state.py`
- Delete: `mti_digest/codex.py` sau khi Codex adapter tự chủ
- Delete: `mti_digest/report.py`
- Delete: `mti_digest/publisher.py`
- Delete: `mti_digest/adapters/processing/`
- Modify/delete legacy-only tests
- Strengthen: `tests/architecture/test_dependency_rules.py`

**Steps:**

- [ ] Chạy GitNexus impact cho từng file/symbol và migrate consumer còn sót.
- [ ] Thêm AST/import graph test cấm toàn bộ legacy module trong package và
  scripts production.
- [ ] Xóa từng nhóm nhỏ; sau mỗi nhóm chạy import collection + focused tests.
- [ ] Không xóa historical design/plan; đánh dấu chúng superseded nếu mô tả
  runtime cũ.
- [ ] Chạy:

```bash
uv run pytest --collect-only
uv run pytest -v
uv run ruff check .
uv run ruff format --check .
uv run mypy mti_digest
git diff --check
```

- [ ] Re-index:

```bash
gitnexus analyze
gitnexus status
```

- [ ] Commit:

```bash
git add -A
git commit -m "refactor: remove legacy digest architecture"
```

**Done when:** repository chỉ còn một production architecture và không có
compatibility wrapper.

---

## Phase 6 — Documentation và extension recipes

### Task 19: Viết lại handbook theo kiến trúc cuối

**Files:**

- Refactor: `README.md`
- Refactor: `docs/README.md`
- Refactor: `docs/architecture/`
- Refactor: `docs/development/`
- Refactor: `docs/operations/`
- Refactor: `docs/reference/`
- Create/modify: `tests/docs/test_traceability.py`

**Steps:**

- [ ] README là entrypoint: hệ thống làm gì, luồng chính, cây thư mục cấp cao,
  quick start, production status và link đến handbook.
- [ ] Architecture mô tả dependency direction, object graph, sequence của
  triggered/realtime, state/manifest invariants và pattern đang dùng.
- [ ] Reference có cây thư mục đầy đủ; mỗi package/file quan trọng ghi owner,
  input/output, public symbols, failure modes và test liên quan.
- [ ] Development recipes bắt buộc có checklist cho:
  thêm LLM; thêm source; thêm publisher; thêm state store; thêm renderer;
  thêm rule; thêm pipeline stage; thêm runtime mode; thêm config field; đổi
  interval/schedule; đổi schema LLM; thêm CLI command; thêm systemd unit;
  thay report format; thêm retry/metrics; migrate state schema.
- [ ] Mỗi recipe chỉ rõ file cần sửa, file không được sửa, tests, validation,
  deployment và rollback.
- [ ] Runbook mô tả startup, validation, manual trigger, log diagnosis,
  checkpoint recovery, delivery failure, Codex/DNS/auth failure, rollback và
  secret rotation.
- [ ] Traceability test đảm bảo mọi production package/script/config section
  có tài liệu và mọi link nội bộ tồn tại.
- [ ] Chạy:

```bash
uv run pytest tests/docs -v
git diff --check
```

- [ ] Commit:

```bash
git add README.md docs tests/docs
git commit -m "docs: publish maintainable system handbook"
```

**Done when:** một intern có thể lần từ README đến đúng extension recipe và
hoàn thành thay đổi nhỏ mà không phải đọc toàn bộ implementation.

### Task 20: Final consistency audit

**Steps:**

- [ ] Kiểm tra graph: không dependency ngược, cycle hoặc provider leak.
- [ ] Kiểm tra naming: một thuật ngữ cho mỗi concept; file/class/function theo
  glossary.
- [ ] Kiểm tra duplicate logic: run-id, config loading, rule projection,
  checkpoint commit, report path và systemd constants chỉ có một owner.
- [ ] Kiểm tra dead code, stale docs, unused config và orphan tests.
- [ ] Chạy full verification:

```bash
uv sync --frozen
uv run ruff check .
uv run ruff format --check .
uv run mypy mti_digest
uv run pytest -v
python -m mti_digest validate --config config/production.toml
python -m mti_digest compile-deployment --config config/production.toml --output-dir .test-tmp/final-systemd
git diff --check
gitnexus analyze
gitnexus status
```

- [ ] Review độc lập theo SOLID checklist và production invariants.
- [ ] Chỉ merge khi mọi gate xanh và rollback command đã được thử trên staging
  hoặc dry-run deployment.

## Thứ tự ưu tiên và phụ thuộc

```text
Baseline/quality
    ↓
Domain models → unified ports → one run lifecycle
    ↓
Unified config → typed composition → thin CLI
    ↓
Source → analyzer pipeline → report/publisher → repositories
    ↓
Triggered/realtime runtime → deployment → scripts
    ↓
Triggered gate → realtime gate → remove legacy
    ↓
Handbook → final audit
```

Không được chạy song song các task cùng sửa `composition/factory.py`,
`configuration` hoặc application lifecycle. Adapter tasks 9, 11 và 12 có thể
chạy song song sau Task 8 nếu contract ở Tasks 3–5 đã đóng băng.

## Definition of Done toàn dự án

- Một config production, một object graph, một lifecycle owner.
- Không legacy module/wrapper/import.
- Không `Any/object` ở public boundary.
- Thêm provider hoặc stage không sửa domain/use case.
- Triggered và realtime dùng chung application core.
- State/manifest tương thích production.
- Source, analyzer, publisher và repository có reusable contract tests.
- Architecture/type/lint/test/deployment/docs gates chạy trong CI.
- systemd, runbook và production paths không drift.
- README/handbook đủ để intern duy trì và mở rộng hệ thống.
