# Học tập và mở rộng hệ thống (Software Design & System Extension Guide)

Scope: MTI_LOCAL executes on a Windows development workstation at repository root `<repo-root>` (e.g., `D:/MTI_LOCAL`), using local SQLite databases and in-session realtime workers. Server deployment is containerized via Docker and Docker Compose (`Dockerfile` and `docker-compose.yml`).

This document serves both as an onboarding guide for new developers and as a tactical playbook for extending the codebase. The objective is not merely to memorize pattern names, but to understand **how to introduce changes into the correct architectural boundary, protect critical invariants, and run targeted tests proportional to risk**.

---

## 1. Learning Objectives (Kết quả học tập)

Upon completing this guide, a developer should be able to:
1. Explain why domain and application layers never directly import external libraries like Telegram or HTTP clients.
2. Trace an incoming message from external ingestion to the atomic SQLite checkpoint commit.
3. Distinguish between configurable deployment policies and immutable business invariants.
4. Add a new port implementation without modifying consuming services.
5. Identify and rectify violations of SRP, ISP, DIP, and LSP in real code.
6. Select appropriate design patterns (Strategy, Adapter, Repository, Factory/Registry, Decorator, State Machine) for new features.
7. Safely modify rules, configurations, and LLM contracts in the proper sequence.
8. Determine the minimal test suite needed to verify a given change.

---

## 2. Lộ trình đọc code cho người mới (Code Reading Roadmap for New Developers)

Do not navigate the codebase alphabetically. Follow this top-down path from high-level abstractions to concrete implementations:

### Session 1: Business Ubiquitous Language & Execution Flow
1. [README.md](../README.md): Understand the Windows operational environment and profile layout.
2. `mbi/domain/models.py`: Read pure domain models (`Message`, `ObservationFeatures`, `Incident`, `IncidentRevision`).
3. `mbi/application/ports.py`: Inspect the abstract Protocol definitions representing ports.
4. `mbi/application/run_digest.py`: Trace `RunDigest.execute()` to understand the end-to-end batch transaction lifecycle.
5. `tests/application/test_run_digest.py`: Review how unit tests verify atomic transactional boundaries.

*Self-Check Questions*:
- What does a `Checkpoint` represent?
- Why does the SQLite operational store commit outbox intents and the checkpoint before draining messages?
- What state is recorded when no new messages arrive in a batch?

### Session 2: LLM Contracts & Validation Pipelines
1. `mbi/application/stages.py`: Understand pipeline stages (sanitize, chunk, extract, validate, resolve, synthesize).
2. `mbi/application/analysis_pipeline.py`: Trace how messages flow through parsing stages.
3. `config/profiles/<id>/schemas/`: Review `extraction.schema.json` and `synthesis.schema.json`.
4. `config/profiles/<id>/prompts/`: Review prompt templates (`extract.md`, `synthesize.md`).
5. `mbi/adapters/analysis/commandcode.py` & `codex.py`: Study how raw LLM responses are parsed and normalized.
6. `tests/contracts/test_analyzer_contract.py`: Review the substitutability contract enforced across all analyzer implementations.

*Self-Check Questions*:
- How are expected message IDs injected into the JSON extraction schema?
- What is the difference between payload normalization and business accounting validation?
- Why is valid JSON syntax alone insufficient to consider an analysis successful?

### Session 3: Composition, Configuration & DI
1. `config/platform.toml` & `config/profiles/<id>/`: Understand profile configuration bundles.
2. `mbi/configuration/models.py` & `loader.py`: Study how configurations are parsed into typed dataclasses.
3. `mbi/composition/registry.py` & `builtins.py`: Inspect how component builders are registered.
4. `mbi/composition/application.py`: Trace `build_profile_application()` as the Composition Root.

*Self-Check Questions*:
- Which configuration keys become part of the public contract?
- Which environment variable secrets are allowlisted for interpolation?
- Where are concrete adapter instances created and wired together?

### Session 4: Runtime, API & Operational Control
1. `start.py`, `Start-MBI.ps1`, and `mbi/local_runtime.py`: Trace Windows environment initialization.
2. `mbi_api/app.py` and `mbi/runtime/session_realtime.py`: Understand how `SessionRealtimeManager` manages background workers.
3. `mbi/runtime/realtime.py` & `triggered.py`: Compare realtime dispatch policies with batch runs.
4. `mbi_api/`: Inspect Starlette route handlers and the background job runner (`data/admin/jobs.sqlite`).
5. `docs/control-and-activation.md` and [Windows Operations Runbook](operations-runbook.md).

*Self-Check Questions*:
- Where are session workers started, retried, and cancelled?
- Why does setting `MBI_LOCAL_MANUAL_ONLY=1` not disable the in-session realtime listener?
- When do configuration updates take effect?

---

## 3. Using GitNexus for Code Intelligence (Cách dùng GitNexus khi học hoặc sửa)

Before undertaking non-trivial code modifications:
1. Verify index freshness: `node .gitnexus/run.cjs status`
2. If index is stale: `node .gitnexus/run.cjs analyze --index-only`
3. Query concepts: `query({search_query: "concept"})`
4. Inspect context of symbol owner: `context({name: "symbolName"})`
5. Analyze blast radius: `impact({target: "symbolName", direction: "upstream"})`
6. Post-modification: verify graph consistency with `detect_changes({scope: "all"})`

---

## 4. Clean Code Principles in Practice (Học Clean Code qua MTI)

- **Intent-Revealing Names**: `last_processed_message_id` is preferred over `offset`; `delivered_uncommitted` is preferred over `partial`; `RunDigestDependencies` is preferred over `services`.
- **Single Level of Abstraction**: Functions orchestrate steps at a uniform abstraction level without mixing low-level JSON parsing with high-level transaction commits.
- **Fail Fast, Fail Open Where Safe**: Validation failures during configuration loading abort immediately. Conversely, ambiguity in incident candidate matching fails open (`uncertain`) to ensure potential threats are never silently suppressed.

---

## 5. SOLID Scenarios in MTI (Học SOLID qua tình huống)

- **SRP**: `RunDigest` orchestrates the batch sequence; it does not format Telegram Markdown messages or query SQLite tables.
- **OCP**: Introducing a new LLM analyzer (such as `CommandCodeAnalysisBackend`) requires registering an adapter without modifying `RunDigest` or `AnalysisPipeline`.
- **LSP**: Every `AnalysisBackend` must return valid observations for all expected message IDs or raise a standardized `AnalysisError`.
- **ISP**: Separate `MessageSource` from `RealtimeMessageSource` so batch runners do not depend on streaming event loops.
- **DIP**: `AnalysisPipeline` depends on the `AnalysisBackend` protocol, never on concrete HTTP or CLI implementations.

---

## 6. Design Pattern Selection Guide (Chọn design pattern đúng lúc)

- **Strategy**: When an algorithm or runtime behavior needs to vary independently (e.g., dispatch policies, multi-model fallback strategies).
- **Adapter**: When converting third-party APIs or formats into internal domain protocols (e.g., Command Code REST API, Telegram).
- **Repository**: When abstracting atomic persistence operations from underlying SQL or filesystem mechanics.
- **Factory + Registry**: When object graphs are resolved dynamically based on validated configuration strings.
- **Decorator**: When adding cross-cutting concerns (retry, logging, caching) without altering core contracts.
- **State Machine**: When managing multi-stage lifecycles with strict invalid transition safeguards.

---

## 7. Standard Modification Workflow (Quy trình thay đổi chuẩn)

1. Identify the owning subsystem and target layer.
2. Run GitNexus impact analysis to evaluate upstream callers.
3. Write or update contract tests first.
4. Implement the modification within the adapter or domain layer.
5. Update configuration schemas if new keys are introduced.
6. Verify locally with focused test suites.

---

## 8. Recipe: thêm hoặc sửa rule (Add or Modify a Threat Rule)

Threat rules in `config/profiles/<id>/rules.toml` govern detection logic and deduplication correlation:
1. Open `config/profiles/<id>/rules.toml`.
2. To add a rule, create a new `[[rules]]` block with:
   - `id`: Unique string identifier (e.g., `rule-cve-critical`).
   - `name`: Descriptive rule name.
   - `catalogs`: Associated threat catalogs (e.g., `["vulnerability", "malware"]`).
   - `severity`: Default severity level (`low`, `medium`, `high`, `critical`).
   - `ttl_hours`: Time correlation window for deduplicating observations into the same incident.
   - `identity_fields`: Key fields used for candidate matching (e.g., `["cve_ids", "affected_vendors"]`).
   - `material_fact_types`: Allowlisted fact types that trigger a new revision when updated.
   - `authoritative_sources`: Domain names whose confirmations elevate incident confidence.
3. Verify rule syntax using `uv run python -m mbi validate --profile <id>`.
4. Run regression tests: `pytest tests/contracts/test_rule_contract.py`.

---

## 9. Recipe: thêm catalog hoặc priority (Add a Catalog or Priority Level)

1. Update `rules.toml` under `[catalogs]` or `[priorities]`.
2. If new priority levels are added, verify mapping in `mbi/domain/models.py`.
3. Validate bundle configuration: `uv run python -m mbi validate --profile <id>`.

---

## 10. Recipe: đổi model LLM / Analyzer (Switch LLM / Analyzer Model)

1. For the zero-binary Command Code REST API / Fallback Analyzer, configure model tiers in `config/models.toml` or `config/profiles/<id>/providers.toml` (e.g., `primary = "command-r-plus"`, `secondary = "command-r"`).
2. Set or update the provider API key in your `.env` file (e.g., `COMMANDCODE_API_KEY`).
3. If prompt parameters or output extraction schemas require adjustment, review `prompts/extract.md` and `prompts/synthesize.md`.
4. Verify analyzer execution: `pytest tests/test_commandcode_analyzer.py tests/test_fallback_analysis.py`.

---

## 11. Recipe: thêm một LLM/analyzer provider (Add an LLM / Analyzer Provider)

Adding a new LLM provider (such as the zero-binary Command Code REST API adapter):
1. **Define Adapter**: Create an adapter in `mbi/adapters/analysis/` implementing `AnalysisBackend` protocol (`extract()`, `synthesize()`, `name`).
2. **Handle Fencing & Decoders**: Parse responses using non-greedy markdown fence strippers and `json.JSONDecoder().raw_decode()`.
3. **Normalize Payloads**: Convert both dictionary and array responses into standard `ObservationFeatures` models.
4. **Resilience & Cooldown**: Implement circuit breakers that enter cooldown upon HTTP 429 rate limits or transient errors.
5. **Configuration**: Register allowed configuration keys in `mbi/configuration/loader.py` and declare provider parameters in `providers.toml`.
6. **Registration**: Bind the builder in `mbi/composition/builtins.py`:
   ```python
   registry.analyzers.register("my-llm", build_my_llm_analyzer)
   ```
7. **Verification**: Verify substitutability using `tests/contracts/test_analyzer_contract.py` and dedicated unit tests.

---

## 12. Recipe: thay đổi JSON contract LLM (Modify LLM JSON Contracts)

1. Update `schemas/extraction.schema.json` or `schemas/synthesis.schema.json`.
2. Update corresponding prompt templates in `prompts/`.
3. Update `ObservationFeatures` or stage normalizers in `mbi/application/stages.py`.
4. Run accounting and pipeline tests: `pytest tests/application/test_analysis_pipeline.py`.

---

## 13. Recipe: thêm source provider (Add a Message Source Provider)

1. Implement `MessageSource` (and optionally `RealtimeMessageSource`) in `mbi/adapters/sources/`.
2. Ensure messages are returned in ascending ID order without omitting IDs.
3. Register builder in `mbi/composition/builtins.py`.
4. Add component configuration in `config/profiles/<id>/components.toml`.
5. Verify behavior with `tests/contracts/test_source_contract.py`.

---

## 14. Recipe: thêm publisher (Add a Report Publisher)

1. Implement `ReportPublisher` protocol in `mbi/adapters/publishers/`.
2. Ensure `publish()` returns a `DeliveryReceipt` upon successful delivery.
3. Register in `mbi/composition/builtins.py`.
4. Verify using publisher contract tests.

---

## 15. Recipe: thêm renderer hoặc report format (Add a Renderer or Report Format)

1. Implement `ReportRenderer` in `mbi/adapters/renderers/`.
2. Register the format in `mbi/composition/builtins.py`.

---

## 16. Recipe: thêm report store (Add a Report Store)

1. Implement `ReportStore` protocol in `mbi/adapters/reports/`.
2. Verify atomic file writes and retention pruning.

---

## 17. Recipe: thêm state store (Add a State Store)

1. Implement `OperationalStateStore` and transaction context manager protocols.
2. Ensure checkpoint updates and incident mutations commit in a single atomic transaction.
3. Validate with `tests/contracts/test_state_store_contract.py`.

---

## 18. Recipe: thêm pipeline stage (Add a Pipeline Stage)

1. Define stage input and output dataclasses.
2. Implement stage execution in `mbi/application/stages.py`.
3. Integrate into `AnalysisPipeline.execute()`.
4. Update unit tests in `tests/application/test_analysis_pipeline.py`.

---

## 19. Recipe: thêm config field hoặc responsibility include (Add a Configuration Field)

1. Add the typed field to the appropriate model in `mbi/configuration/models.py`.
2. Add validation rules in `mbi/configuration/loader.py`.
3. If editable via Web UI, add field metadata in `ui/_lib/config_bundle.py`.

---

## 20. Recipe: đổi lịch hoặc interval (Modify Batch Schedule or Interval)

1. Edit `[service]` parameters in `config/profiles/<id>/service.toml`.
2. Update `batch_window_seconds` or trigger limits.

---

## 21. Recipe: thêm dispatch policy (Add a Dispatch Policy)

1. Implement `DispatchPolicy` protocol in `mbi/application/dispatch_policies.py`.
2. Register in `mbi/composition/builtins.py`.

---

## 22. Recipe: thêm runtime mode (Add a Runtime Mode)

1. Implement runtime strategy protocol in `mbi/runtime/`.
2. Wire strategy resolution in `mbi/composition/application.py`.

---

## 23. Recipe: thêm CLI command (Add a CLI Command)

1. Add subcommand parser and handler in `mbi/cli.py`.
2. Map exit codes according to the error taxonomy.
3. Verify with `tests/test_cli.py`.

---

## 24. Recipe: thay đổi cấu hình Docker / Container Deployment (Container Deployment Configuration)

1. Production deployments utilize multi-stage Docker containerization (`Dockerfile` and `docker-compose.yml`).
2. Update dependencies, build stages, environment variables (`COMMANDCODE_API_KEY`, Telegram tokens), or volume mounts in `docker-compose.yml`.
3. To rebuild and launch the containerized service: `docker compose up -d --build`.
4. Run container configuration checks: `pytest tests/test_operations.py`.
5. For unit compiler testing of legacy unit specifications, see `mbi/deployment/systemd_compiler.py` and `tests/deployment/test_systemd_compiler.py`.

---

## 25. Recipe: thêm retry, logging hoặc metrics (Add Retry, Logging, or Metrics)

1. Implement decorator class wrapping target port protocol.
2. Apply decorator in `mbi/composition/builtins.py`.

---

## 26. Recipe: thay đổi state schema (Modify the State Schema)

1. Create migration script in `mbi/adapters/state/migrations/`.
2. Update schema definition in `mbi/adapters/state/sqlite_schema.py`.
3. Add migration tests verifying data preservation: `tests/adapters/test_schema_migration.py`.

---

## 27. Recipe: thêm provider secret (Add a Provider Secret)

1. Add environment variable key to allowlist in `mbi/configuration/loader.py`.
2. Add key documentation to `.env.example`.
3. Set secret value in local `.env`.

---

## 28. Recipe: đổi retention (Modify Retention Policies)

1. Update `config/profiles/<id>/retention.toml`.
2. Adjust maximum age or count limits.

---

## 29. Recipe: đổi Telegram destination (Modify Telegram Destination)

1. Update `chat_id` or `topic_id` in `config/profiles/<id>/providers.toml`.
2. Test delivery using `uv run python -m mbi probe-delivery --profile <id>`.

---

## 30. Recipe: thêm artifact stage (Add an Artifact Stage)

1. Implement artifact writer in `mbi/adapters/reports/`.
2. Connect stage to `RunDigest` execution flow.

---

## 30b. Recipe: thêm một kênh giám sát mới (Multi-Channel Profile Abstraction)

1. Copy template bundle from `config/templates/profile/` to `config/profiles/<new-id>/`.
2. Configure `profile.toml`, `service.toml`, `runtime.toml`, `components.toml`, `providers.toml`, and `rules.toml`.
3. Ensure runtime paths point to local directory structure (`data/<new-id>/...`).
4. Initialize Telegram credentials and run `uv run python -m mbi validate --profile <new-id>`.

---

## 30c. Recipe: Kiến trúc Fullstack Decoupled (Starlette ASGI API + React SPA)

The Admin Console decouples the Starlette backend from the React SPA:
1. API endpoints live under `mbi_api/`.
2. Frontend source lives under `ui/frontend/`.
3. `start.py` serves compiled assets from `ui/frontend/dist` on port 8501.
4. When editing React code, run `npm run dev` in `ui/frontend` (port 5173 proxies to 8501).
5. Build production bundle with `npm run build` before deployment.

---

## 31. Ma trận test vừa đủ (Targeted Testing Matrix)

Execute tests proportional to the scope of your changes:

| Modification Scope | Targeted Test Suites |
| --- | --- |
| Detection rules (`rules.toml`) | `pytest tests/contracts/test_rule_contract.py` |
| LLM prompts / schemas | `pytest tests/application/test_analysis_pipeline.py` |
| Analyzer adapter (`commandcode.py`) | `pytest tests/test_commandcode_analyzer.py tests/test_fallback_analysis.py` |
| Telegram source / publisher | `pytest tests/contracts/test_source_contract.py tests/contracts/test_publisher_contract.py` |
| Transaction logic (`RunDigest`) | `pytest tests/application/test_run_digest.py` |
| State store / Schema migrations | `pytest tests/contracts/test_state_store_contract.py` |
| Windows runtime & workers | `pytest tests/test_local_runtime.py tests/test_session_realtime.py` |
| Documentation & Traceability | `pytest tests/docs/test_traceability.py tests/ui/test_docs.py` |

---

## 32. Definition of Done Checklist (Checklist Definition of Done)

- [ ] Code follows Hexagonal Ports and Adapters boundaries.
- [ ] No direct imports of adapters from domain or application layers.
- [ ] Contract tests pass for all modified or new port implementations.
- [ ] Targeted test suite executed and passing.
- [ ] GitNexus change detection returns clean status (`node .gitnexus/run.cjs detect-changes --scope all`).
- [ ] Documentation updated to reflect changes without exposing secrets or hardcoded paths.

---

## 33. Exercises for Developers (Bài tập cho intern)

1. Trace `SessionRealtimeManager` in `mbi/runtime/session_realtime.py` and explain how worker cancellation is orchestrated during process shutdown.
2. Implement a mock `AnalysisBackend` that triggers a circuit breaker cooldown and verify that `FallbackAnalysisBackend` gracefully cascades to the secondary model.
3. Use `scripts/agent_ops.py` with `--dry-run` to preview merging two test incidents.

---

## 34. Glossary of Ubiquitous Language (Từ điển thuật ngữ)

- **Checkpoint**: Durably committed source position in the channel message stream.
- **RunDigest**: Core application use case orchestrating the atomic batch ingestion, analysis, resolution, and commit sequence.
- **Incident**: Cross-batch security occurrence tracking entities, malware, and CVEs.
- **Revision**: Recorded modification or material update to an existing incident.
- **Outbox**: Transactional buffer holding outbound messages awaiting delivery to external publishers.
- **Receipt**: Permanent cryptographic or transport confirmation of successful message transmission.
