# Bản đồ codebase

Các file điều phối bổ sung: `mti_digest/__main__.py` gọi CLI; `mti_digest/configuration/validation.py` giữ lỗi validation; `mti_digest/deployment/models.py` giữ value object unit/plan/path.

Tài liệu này là catalog cho người tiếp quản. “Input/output” là contract cấp module; public symbol là điểm nên đọc trước khi sửa. Test chỉ nêu các suite chính, không phải danh sách duy nhất.

## Cây thư mục đầy đủ

```text
README.md                         entrypoint vận hành/kỹ thuật
AGENTS.md                         context GitNexus generated
config/
  production.toml                 entrypoint v2
  service.toml runtime.toml components.toml pipeline.toml
  providers.toml mti_digest_rules.toml resilience.toml retention.toml schema.json
mti_digest/
  __main__.py cli.py errors.py
  domain/models.py
  application/ ports.py run_digest.py analysis_pipeline.py stages.py
  configuration/ models.py loader.py validation.py
  composition/ application.py registry.py builtins.py
  adapters/ analysis/codex.py source/telegram.py publishing/telegram.py
            report/markdown.py report/filesystem.py state/_atomic.py
            state/checkpoint.py state/manifest.py
  runtime/ contracts.py triggered.py realtime.py dispatch.py state_machine.py
  deployment/ models.py systemd_compiler.py
  prompts/ extract.md synthesize.md; schemas/ extraction.schema.json synthesis.schema.json
scripts/ analyze_recent_mti.py check_production_readiness.py export_unread_mti.py
         production_client.py rebase_recent_mti.py setup_telegram_session.py validate_quality.py
systemd/ mti-digest-overnight.service mti-digest-overnight.timer
         mti-digest-realtime.service mti-digest-realtime-start.timer
         mti-digest-realtime-stop.service mti-digest-realtime-stop.timer
deploy.sh
tests/ domain application architecture composition contracts deployment runtime scripts docs
docs/ architecture development operations reference superpowers
```

## Danh mục thành phần

| Đường dẫn | Owner/trách nhiệm | Input → output/public symbol | Lỗi/config | Test/ảnh hưởng mở rộng |
| --- | --- | --- | --- | --- |
| `mti_digest/domain` | Domain | message, policy, report/state value object → `Message`, `Checkpoint`, `AnalysisPolicy`, `AnalysisResult`, `RunManifest`, `RunOutcome` | Không có I/O/config; value invalid bị từ chối | `tests/domain`; đổi sẽ lan mọi port/contract |
| `mti_digest/domain/models.py` | Domain model | dữ liệu immutable → dataclass/`Report` Protocol | invariant type/shape | `tests/domain/test_models.py`; chỉ sửa khi business language đổi |
| `mti_digest/application` | Use case/pipeline | domain + ports → report/delivery/checkpoint | `DigestError` subclass, policy/batch | `tests/application`, acceptance; không import concrete adapter |
| `mti_digest/application/ports.py` | Port owner | capability interface → `MessageSource`, `Analyzer`, `ReportPublisher`, repository/lock Protocol | contract mismatch | `tests/contracts`; thay port buộc migrate mọi adapter |
| `mti_digest/application/run_digest.py` | Run lifecycle | request/dependencies → `RunDigest.execute`, `RunOutcome` | Source/analysis/validation/delivery/state; manifest failure | `tests/application/test_run_digest.py`, `tests/test_acceptance.py`; delivery-before-checkpoint là load-bearing |
| `mti_digest/application/analysis_pipeline.py` | Analysis orchestration | chunk/policy/artifact → extraction/synthesis result | schema/stage validation | `tests/application/test_analysis_pipeline.py`; thêm stage theo recipe |
| `mti_digest/application/stages.py` | Pure pipeline stage | `Message`/JSON → chunks, checked results, `ArtifactNamespaces` | missing/extra ID, unknown rule/evidence/schema | pipeline/validation tests; stage order is contract |
| `mti_digest/configuration` | Config typed/strict | TOML+env → `ProductionConfig` | `ConfigError`; unknown/missing/invalid field | `tests/test_configuration.py`; thêm field/include ở đây |
| `mti_digest/configuration/models.py` | Config values | parsed field → immutable schedule/provider/rule config | type/range from loader | configuration tests; public config contract |
| `mti_digest/configuration/loader.py` | Loader | production entrypoint/includes/env → validated config+hash | duplicate include/rule, schedule overlap, missing env | configuration tests; no adapter reads raw env for config |
| `mti_digest/configuration/validation.py` | Validation types | invalid config → `ConfigSchemaError/ConfigValueError` | config exit 10 | configuration tests |
| `mti_digest/composition` | Composition Root | config+registry → immutable `Application` | unresolved/duplicate component | `tests/composition`; only layer selecting concrete adapters |
| `mti_digest/composition/application.py` | Application factory + maintenance use cases | `ProductionConfig` → encapsulated `Application`; run/realtime/probe/rebase/sample operations | registry/config/source/state failures | factory/bootstrap/scripts tests; primary extension wiring point |
| `mti_digest/composition/registry.py` | Registry | component name → source/analyzer/renderer/publisher/state-store/report-store/policy builder | duplicate/unresolved names | registry tests; add named provider/policy here |
| `mti_digest/composition/builtins.py` | Built-ins | production config → Telegram/Codex/filesystem/microbatch builders | concrete provider config | composition tests; keep no business policy |
| `mti_digest/adapters/analysis` | Codex adapter | chunk/policy → JSON/result | `AnalysisError`, timeout/retry/redaction/schema | `tests/test_codex.py`, analyzer contract; LLM/schema extension point |
| `mti_digest/adapters/analysis/codex.py` | Codex CLI transport | prompt/input/rules/schema → `CodexAnalysisAdapter` | non-zero CLI, result JSON, timeout, secret redaction | Codex/pipeline tests; POSIX permission enforcement |
| `mti_digest/adapters/source` | Source adapter | provider message → domain `Message`, listener | `SourceError`, reconnect/pagination | source/Telegram contract tests; add source here |
| `mti_digest/adapters/source/telegram.py` | Telegram read-only source | Telethon/channel/checkpoint → `TelegramMessageSource` | session/auth/network/entity | `tests/test_source.py`, source contract; never change unread flag |
| `mti_digest/adapters/publishing` | Delivery adapter | rendered report/path → `DeliveryReceipt` | delivery/retry/HTTP/redaction | publisher contract; new destination/publisher here |
| `mti_digest/adapters/publishing/telegram.py` | Telegram Bot API | summary+document → `TelegramReportPublisher.publish` | partial delivery fails; retries configured | `tests/test_publisher.py`, publisher contract |
| `mti_digest/adapters/report` | Renderer + report-store adapters | analysis/context → rendered report → file | rendering/file/retention | report renderer contract; new format/store here |
| `mti_digest/adapters/report/markdown.py` | Markdown renderer | result/context → `RenderedReport` | formatting/evidence link/filename | `tests/test_report.py`, renderer contract |
| `mti_digest/adapters/report/filesystem.py` | Report store | report → path; prune | filesystem retention | report tests; retention owner |
| `mti_digest/adapters/state` | Durable repository | checkpoint/manifest → atomic JSON | lock/durability/invalid state | state contract/acceptance; migration owner |
| `mti_digest/adapters/state/checkpoint.py` | Checkpoint + run lock | ID → `FilesystemCheckpointRepository` | monotonic lock/atomic failure | state/acceptance tests; no manual live edit |
| `mti_digest/adapters/state/manifest.py` | Audit manifest | `RunManifest` → JSON per run ID | invalid path/JSON/write | state/application tests; records delivery status |
| `mti_digest/runtime` | Mode orchestration | application request/deps + time/listener → run lifecycle | cancel/reconnect/invalid state | runtime tests; no direct adapter choice |
| `mti_digest/runtime/triggered.py` | One-shot runtime | request/deps → `TriggeredRuntime.run` | delegates RunDigest errors | runtime tests |
| `mti_digest/runtime/realtime.py` | Listener lifecycle | source/listener/policy → `RealtimeRuntime` | source timeout/reconnect/flush | realtime tests; mode extension point |
| `mti_digest/runtime/dispatch.py` | Dispatch policy | message stream → immediate/microbatch release | invalid interval, duplicate handling | dispatch tests; add policy strategy here |
| `mti_digest/runtime/state_machine.py` | Lifecycle state | transition request → `RealtimeStateMachine` | invalid transition | realtime tests |
| `mti_digest/runtime/contracts.py` | Runtime policy contract | config/state → runtime Protocol | contract misuse | runtime tests |
| `mti_digest/deployment` | Pure systemd compiler | `ProductionConfig` → `DeploymentPlan/SystemdUnit` | invalid schedule/unit output | deployment tests; add unit/mode here |
| `mti_digest/deployment/systemd_compiler.py` | Compiler | service config → `.service/.timer` content | structured/raw calendar error | exact output/drift tests |
| `mti_digest/cli.py` | Operational facade | argv/config → command/exit code | stable 10/20/30/40/50/60/75 | `tests/test_cli.py`; add command here |
| `mti_digest/errors.py` | Error taxonomy | internal failure → `DigestError` subclasses | CLI mapping | CLI/application tests |
| `mti_digest/prompts` | LLM instructions | policy+input files → extract/synthesize prompt | prompt injection treated as data | Codex/schema tests; deploy with schema change |
| `mti_digest/schemas` | Structured output contract | LLM JSON → extraction/synthesis schema | contract mismatch | Codex/validation tests |
| `scripts/analyze_recent_mti.py` | Sample-analysis facade | config/env/recent N → Application maintenance operation → local Markdown artifact | provider/source/analysis errors | scripts tests; not scheduled service |
| `scripts/check_production_readiness.py` | Readiness audit | mode/config/dependencies → check results | missing config/session/Codex/git state | production readiness tests |
| `scripts/export_unread_mti.py` | Export facade | Application unread operation → Markdown export | source/render errors | export tests; does not alter flags |
| `scripts/production_client.py` | Script composition helper | config/env → `Application` | config/build failure | script tests |
| `scripts/rebase_recent_mti.py` | Controlled checkpoint maintenance facade | config/env/limit → atomic Application rebase operation | state/source failures | operational script tests; high-risk operator action |
| `scripts/setup_telegram_session.py` | Session bootstrap | config → session file | interactive auth/path/permission | script tests; run as service user procedure |
| `scripts/validate_quality.py` | CI local quality gate | source/tests → exit status | Ruff/mypy/format failure | architecture quality wiring |
| `config/production.toml` | Config root | include list → v2 bundle | invalid includes/version | configuration tests; single source entrypoint |
| `config/service.toml` | Service schedule | mode/timezone/days/schedule → runtime/deployment | overlap/nonpositive/bounds | config+systemd+runtime tests |
| `config/runtime.toml` | Runtime paths | paths → repositories/artifacts | bad path permission at operation | config/operations tests |
| `config/components.toml` | Component selection | names → registry builders | unresolved component | config/composition tests |
| `config/pipeline.toml` | Batch policy | message/character limits → chunking | invalid positive limits | pipeline/config tests |
| `config/providers.toml` | Provider references | env refs/model/binary → adapters | missing secret/binary/session | config/readiness tests |
| `config/mti_digest_rules.toml` | Rule policy | catalogs/rules → `AnalysisPolicy` | duplicate/unknown rule criteria | config/pipeline tests |
| `config/resilience.toml` | Retry/timeout policy | limits → Codex/publisher | nonpositive values | config/Codex/publisher tests |
| `config/retention.toml` | Report retention | days → report store | invalid retention | config/report tests |
| `config/schema.json` | Reference schema | documented config shape → tooling/reference | không thay loader strict | configuration tests là chuẩn thực thi |
| `systemd/mti-digest-overnight.service` | Generated batch service | compiler output → batch 07:00 | drift/hardening/path mismatch | byte-exact deployment/operations tests |
| `systemd/mti-digest-overnight.timer` | Generated overnight timer | config schedule → batch service | calendar drift | byte-exact deployment tests |
| `systemd/mti-digest-realtime.service` | Generated listener service | config/runtime → realtime process | restart/shutdown/permission failure | byte-exact deployment/runtime tests |
| `systemd/mti-digest-realtime-start.timer` | Generated listener start timer | `active_start` → listener start | calendar drift | byte-exact deployment tests |
| `systemd/mti-digest-realtime-stop.service` | Generated listener stop service | stop timer → graceful service stop | systemctl/permission failure | byte-exact deployment/operations tests |
| `systemd/mti-digest-realtime-stop.timer` | Generated listener stop timer | `active_end` → stop service | calendar drift | byte-exact deployment tests |
| `deploy.sh` | Controlled installer | checkout/config/env → staged runtime/unit activation | shell validation/systemd failure | operations tests; only production install path |
| `tests` | Executable specification | fixture/fake → assertions | test failure blocks change | update nearest layer; `tests/docs` guards handbook |
