# Config-Driven SOLID Architecture Design

**Date:** 2026-07-28
**Status:** Approved
**Scope:** Refactor the existing MTI digest into a centrally configured, modular hexagonal monolith while preserving its delivery and checkpoint guarantees.

## 1. Purpose

The refactor must make the system understandable from its architecture, configuration, and high-level contracts before a reader studies implementation details. A new administrator should be able to understand the system's purpose, runtime modes, dependency boundaries, deployment model, and recovery guarantees in approximately 15 minutes.

The production configuration bundle stored in Git is the single source of truth for:

- Runtime mode.
- Trigger schedule and active days.
- Realtime monitoring windows and dispatch policy.
- Source, analyzer, publisher, and state-store implementations.
- Batch limits, retry policies, report retention, catalogs, and business rules.

Configuration is loaded at process startup. A configuration change takes effect in the next batch or after the corresponding service is replaced by `deploy.sh sync`; hot reload is out of scope.

## 2. Goals

1. Apply SOLID principles at explicit architectural boundaries.
2. Keep application and domain code independent of Telegram, Codex, filesystem, HTTP, and systemd.
3. Provide one composition root that makes the complete dependency graph visible.
4. Make component and runtime selection configuration-driven through typed factories and a static registry.
5. Support the existing triggered mode and a new realtime mode without duplicating message-processing behavior.
6. Preserve at-least-once processing: delivery completes before checkpoint commit.
7. Reject invalid production configuration without interrupting the currently deployed runtime.
8. Make adding an adapter, runtime mode, dispatch policy, or rule a documented and contract-tested operation.
9. Treat architecture and operations documentation as release artifacts.

## 3. Non-Goals

- Dynamic third-party plugin discovery.
- A global service locator.
- An internal event bus.
- Multiple environment overlays.
- A remote configuration service or administration UI.
- Hot-reloading configuration inside a running process.
- Replacing Telegram, Codex, filesystem state, or Telegram Bot API in the first refactor.
- Making checkpoint ordering, atomic state writes, or delivery-before-commit configurable.

## 4. Current Constraints and Risk

The current implementation already has valuable reliability behavior:

- Telegram messages are fetched without advancing Telegram's unread marker.
- A checkpoint advances only after summary and document delivery.
- State and manifests are written atomically.
- A file lock prevents concurrent runs.
- Codex input and output are schema-constrained.
- Secrets are isolated and redacted.

These behaviors are invariants and must remain unchanged during migration.

GitNexus reports LOW blast radius for `DigestPipeline`, `CodexRunner`, and `TelegramPublisher`. The configuration area has the largest coupling: the initial `load_config` analysis found up to 42 affected symbols and 22 direct dependents, which is HIGH risk. The refactor must therefore introduce the new configuration contract behind a compatibility facade and avoid a big-bang replacement.

## 5. Architectural Style

The target is a modular hexagonal monolith.

Dependency direction is:

```text
Entrypoints
    ↓
Composition Root
    ↓
Application
    ↓
Domain

Adapters implement application ports.
Domain and application never import adapters.
```

The architecture uses the following patterns deliberately:

- **Ports and Adapters:** isolate external systems.
- **Strategy:** select runtime and dispatch behavior.
- **Factory:** construct typed components from validated settings.
- **Static Registry:** map stable configuration identifiers to builders.
- **Composition Root:** perform all production dependency wiring in one place.
- **Template Method through composition:** preserve the common message-processing lifecycle while allowing adapter substitution.

The design avoids dynamic imports, global registries, deep inheritance, and hidden event dispatch because those mechanisms make execution flow harder to understand.

## 6. Target Package Structure

```text
mti_digest/
├── domain/
│   ├── models.py
│   └── policies.py
├── application/
│   ├── ports.py
│   └── process_messages.py
├── runtime/
│   ├── contracts.py
│   ├── triggered.py
│   ├── realtime.py
│   └── dispatch.py
├── adapters/
│   ├── source/telegram.py
│   ├── analyzer/codex.py
│   ├── publisher/telegram.py
│   └── state/filesystem.py
├── configuration/
│   ├── models.py
│   ├── loader.py
│   └── validation.py
├── composition/
│   ├── registry.py
│   └── factory.py
├── deployment/
│   ├── models.py
│   └── systemd_compiler.py
├── entrypoints/
│   └── cli.py
└── bootstrap.py
```

The high-level reading order is:

1. `docs/architecture/system-overview.md`
2. `config/production.toml`
3. `mti_digest/application/ports.py`
4. `mti_digest/application/process_messages.py`
5. `mti_digest/runtime/contracts.py`
6. `mti_digest/bootstrap.py`

Implementation-specific adapter files are intentionally later in the reading path.

## 7. Central Production Configuration

There is one production configuration bundle with one entry point:

```text
config/
├── production.toml
├── schema.json
└── rules/
    └── mti.toml
```

`production.toml` may include rule fragments, but it is the only deployment entry point. The bundle is resolved, validated, and hashed as one immutable unit.

An illustrative contract is:

```toml
config_version = 1
includes = ["rules/mti.toml"]

[service]
mode = "realtime"
timezone = "Asia/Ho_Chi_Minh"
active_days = ["monday", "tuesday", "wednesday", "thursday", "friday"]

[service.trigger]
schedule_type = "structured"
every_minutes = 60
active_start = "07:00"
active_end = "18:00"
raw_calendar = ""

[service.realtime]
active_start = "08:00"
active_end = "19:00"
overnight_report_at = "07:00"
morning_report_at = "08:00"
dispatch_policy = "micro_batch"
micro_batch_interval_minutes = 10

[components]
source = "telegram"
analyzer = "codex"
publisher = "telegram"
state_store = "filesystem"
```

The loading pipeline is:

```text
production.toml
→ resolve includes and environment references
→ JSON Schema validation
→ semantic validation
→ immutable AppSettings
→ configuration bundle hash
→ DeploymentPlan and RuntimeGraph
```

Semantic validation must reject:

- Unknown fields.
- Unsupported configuration versions.
- Empty `active_days`.
- Unknown component or strategy identifiers.
- Invalid time zones or time values.
- Overlapping or reversed runtime windows.
- A micro-batch interval that cannot fit inside the realtime window.
- Simultaneous structured scheduling and a raw calendar expression.
- Missing environment references.
- Literal secrets in fields that require environment references.

Errors must identify the exact field path. A failed validation prevents activation of the staged runtime and leaves the active runtime untouched.

Safety invariants are not configurable. Delivery-before-commit, atomic state writes, checkpoint monotonicity, and lock enforcement remain application rules.

## 8. Application Ports

Ports are small capability-focused Python `Protocol` definitions. Batch-only sources are not forced to implement realtime listening.

```python
class MessageSource(Protocol):
    async def fetch_after(
        self,
        checkpoint: Checkpoint,
    ) -> Sequence[Message]: ...


class RealtimeMessageSource(MessageSource, Protocol):
    async def listen(self) -> AsyncIterator[Message]: ...


class Analyzer(Protocol):
    async def analyze(
        self,
        messages: Sequence[Message],
        policy: AnalysisPolicy,
    ) -> AnalysisResult: ...


class ReportPublisher(Protocol):
    async def publish(self, report: Report) -> DeliveryReceipt: ...


class CheckpointStore(Protocol):
    def load(self) -> Checkpoint: ...
    def commit(self, checkpoint: Checkpoint) -> None: ...
```

`ProcessMessagesUseCase` owns the common lifecycle:

```text
normalize input
→ analyze
→ validate accounting
→ render report
→ publish all required outputs
→ commit checkpoint
→ record final manifest
```

Triggered and realtime runtimes invoke the same use case.

## 9. Composition Root and Registry

`bootstrap.py` is the only production composition root:

```python
def build_application(config_path: Path) -> Application:
    settings = load_settings(config_path)
    registry = create_builtin_registry()
    components = ApplicationFactory(registry).create(settings)
    runtime = RuntimeFactory(registry).create(settings, components)
    return Application(settings, components, runtime)
```

The builtin registry is static:

```python
registry.sources.register("telegram", build_telegram_source)
registry.analyzers.register("codex", build_codex_analyzer)
registry.publishers.register("telegram", build_telegram_publisher)
registry.state_stores.register("filesystem", build_filesystem_state)
registry.runtimes.register("triggered", build_triggered_runtime)
registry.runtimes.register("realtime", build_realtime_runtime)
```

The registry is available only while the composition root is building the application. Runtime code receives constructed dependencies, never the registry itself.

## 10. Runtime Modes

### 10.1 Triggered Mode

The deployment compiler converts the structured schedule into systemd timer and oneshot service units. The raw calendar expression is an escape hatch for schedules that cannot be expressed by the structured fields.

Each invocation:

1. Loads and validates the production configuration.
2. Acquires the run lock.
3. Fetches all messages after the committed checkpoint.
4. Calls `ProcessMessagesUseCase`.
5. Exits after recording the run outcome.

### 10.2 Realtime Mode

For each configured active day:

```text
07:00  OvernightBatch
        Fetch from checkpoint, including off-hours or weekend backlog.
        Analyze, publish, and commit.

08:00  RealtimeRuntime starts.
        Perform startup catch-up for messages received since 07:00.
        Publish and commit the 07:00–08:00 batch.
        Open the realtime listener only after catch-up succeeds.

08:00–19:00
        Dispatch incoming messages immediately or through a configured
        micro-batch window.

19:00  Flush the current buffer, close the listener, and stop.
```

With Monday-to-Friday `active_days`, the 07:00 Monday batch includes the weekend backlog.

The runtime state machine is:

```text
OFF_HOURS
  → OVERNIGHT_CATCH_UP
  → OFF_HOURS
  → STARTUP_CATCH_UP
  → MONITORING
  → BUFFERING or FLUSHING
  → MONITORING
  → SHUTTING_DOWN
  → STOPPED
```

The initial strategies are:

- `TriggeredRuntime`
- `RealtimeRuntime`
- `ImmediateDispatchPolicy`
- `MicroBatchDispatchPolicy`

`RealtimeRuntime` must catch up before listening after every restart. The in-memory buffer is disposable; the checkpoint is the durable source of truth. A crash before commit therefore causes safe replay.

At 19:00, a successful flush advances the checkpoint. A failed flush leaves the checkpoint unchanged so the next catch-up processes the messages again.

## 11. Hybrid systemd Deployment

Configuration owns desired behavior; systemd executes the compiled deployment plan.

For triggered mode, the compiler produces:

- One oneshot service.
- One timer derived from structured fields or `raw_calendar`.

For realtime mode, the compiler produces:

- A 07:00 catch-up oneshot and timer.
- A long-running realtime service started at 08:00.
- A 19:00 stop action.
- Ordering that requires startup catch-up before listener activation.

`deploy.sh sync` must:

1. Stage a runtime and resolved configuration bundle.
2. Validate configuration, component resolution, Codex readiness, and session readiness.
3. Compile systemd units.
4. Verify generated units with `systemd-analyze verify`.
5. Stop the active schedule only after staging succeeds.
6. Atomically activate the staged runtime and units.
7. Start the new schedule.

Any failure before activation leaves the active runtime running. Rollback restores the previous runtime and compiled units.

## 12. Error Model

Errors are translated at boundaries:

```text
ConfigurationError
├── SchemaValidationError
├── SemanticValidationError
└── ComponentResolutionError

ApplicationError
├── AnalysisContractError
├── DeliveryIncompleteError
└── CheckpointConflictError

AdapterError
├── SourceUnavailableError
├── AnalyzerUnavailableError
├── PublisherUnavailableError
└── StatePersistenceError

RuntimeError
├── InvalidTransitionError
├── RuntimeAlreadyActiveError
└── ShutdownFlushError
```

Adapters classify failures as retryable or non-retryable. Raw provider errors, credentials, tokens, source content, and sensitive response bodies are not exposed in public errors or manifests.

Broad exception handling is restricted to process boundaries where the application records a safe failure state before exit.

## 13. SOLID Application

- **Single Responsibility:** configuration loading, validation, component construction, use-case orchestration, runtime scheduling, deployment compilation, and external communication live in separate modules.
- **Open/Closed:** new implementations are added through ports, builders, and registry entries without modifying use cases.
- **Liskov Substitution:** implementations must satisfy shared behavioral contract tests, not only matching method signatures.
- **Interface Segregation:** ports expose only required capabilities; realtime listening is separate from batch fetching.
- **Dependency Inversion:** domain and application depend on protocols and immutable settings; concrete adapters are referenced only by composition code.

## 14. Extension Workflow

Adding a source requires:

1. Implementing `MessageSource` or `RealtimeMessageSource`.
2. Adding an adapter builder.
3. Registering a stable component identifier.
4. Extending the configuration schema.
5. Passing shared source contract tests.
6. Documenting configuration and operational behavior.

Adding a runtime mode requires:

1. Implementing `RuntimeStrategy`.
2. Defining a typed configuration branch.
3. Implementing the corresponding deployment compiler strategy.
4. Registering the runtime identifier.
5. Adding deterministic state-machine tests.
6. Documenting schedule, lifecycle, recovery, and rollback behavior.

Neither workflow requires changes to `ProcessMessagesUseCase`.

## 15. Testing Strategy

The verification stack is:

```text
Domain unit tests
→ configuration contract tests
→ shared port contract tests
→ use-case orchestration tests
→ runtime state-machine tests
→ deployment compiler golden tests
→ end-to-end acceptance tests
```

Required scenarios include:

- Exact 07:00, 08:00, and 19:00 behavior using a fake clock.
- Monday catch-up of weekend backlog.
- Startup catch-up before listener activation.
- Immediate and micro-batch strategies with identical checkpoint semantics.
- Crash and restart with uncommitted buffered messages.
- Failed shutdown flush followed by safe replay.
- Invalid configuration leaving the active runtime untouched.
- Generated systemd units matching approved golden files.
- Existing checkpoint, manifest, redaction, Codex schema, and delivery regression tests.

All configuration examples in documentation must be validated by the production parser during tests.

## 16. Documentation and Administrator Onboarding

Documentation is part of the Definition of Done for every contract, component, runtime, or configuration change.

```text
docs/
├── README.md
├── architecture/
│   ├── system-overview.md
│   ├── dependency-rules.md
│   ├── runtime-modes.md
│   ├── data-and-control-flow.md
│   └── decisions/
│       ├── 001-hexagonal-monolith.md
│       ├── 002-config-as-source-of-truth.md
│       └── 003-systemd-hybrid-runtime.md
├── configuration/
│   ├── reference.md
│   ├── scheduling.md
│   └── examples.md
├── operations/
│   ├── deployment.md
│   ├── monitoring.md
│   ├── recovery.md
│   └── rollback.md
└── extensions/
    ├── add-source.md
    ├── add-analyzer.md
    ├── add-publisher.md
    ├── add-runtime-mode.md
    └── add-rule.md
```

The root `README.md` provides a five-minute orientation and points to `docs/architecture/system-overview.md`. The system overview explains, in no more than a 15-minute reading path:

- What the system does.
- Its component and dependency map.
- Triggered and realtime modes.
- The checkpoint and delivery invariant.
- Configuration-to-deployment-to-runtime flow.
- Which high-level files to read.
- Which safety rules must not be made configurable.

Architecture Decision Records preserve the reasoning behind the modular hexagonal monolith, Git-owned configuration, and hybrid systemd model.

## 17. Migration Plan

### Phase 0: Baseline Behavior

- Normalize the test environment.
- Resolve existing test-to-script expectation drift.
- Add characterization tests for CLI, checkpoint, delivery, and manifest behavior.
- Add the initial system overview.
- Make no production behavior change.

### Phase 1: Configuration Contract

- Introduce immutable settings and versioned schema.
- Split loading, resolution, and semantic validation.
- Keep `load_config()` as a compatibility facade.
- Add resolved-bundle hashing and field-path errors.
- Validate documentation examples in tests.

### Phase 2: Ports and Use Case

- Define the small protocols.
- Extract `ProcessMessagesUseCase`.
- Preserve delivery-before-commit ordering.
- Add shared contract and orchestration tests.

### Phase 3: Existing Adapters

- Adapt Telegram source, Codex analyzer, Telegram publisher, and filesystem state to the ports.
- Translate provider exceptions at adapter boundaries.
- Preserve external behavior.

### Phase 4: Composition

- Add the static registry, factories, and `bootstrap.py`.
- Move production wiring out of the CLI.
- Preserve commands and exit codes.

### Phase 5: Triggered Runtime

- Implement `TriggeredRuntime`.
- Add deployment models and systemd compiler.
- Prove generated units equivalent to current behavior.
- Switch production only after acceptance verification.

### Phase 6: Realtime Runtime

- Implement realtime, immediate, and micro-batch strategies.
- Add startup catch-up and shutdown flush.
- Compile 07:00, 08:00, and 19:00 lifecycle units.
- Verify crash, restart, and weekend behavior.

### Phase 7: Documentation Completion

- Complete administrator, configuration, operations, extension, and ADR documents.
- Add automated documentation/config consistency checks.

### Phase 8: Cleanup

- Remove compatibility code only after all consumers migrate.
- Remove legacy units after one stable release.
- Run full tests, production readiness checks, and GitNexus change detection.

## 18. Delivery Rules

Each phase must:

- Produce independently testable, deployable software.
- Keep the regression suite green before the next phase starts.
- Avoid changing configuration format and runtime orchestration in the same commit.
- Include rollback instructions.
- Run GitNexus impact analysis before symbol edits.
- Run GitNexus `detect_changes` before every commit.
- Update schema, tests, and documentation in the same change as a contract modification.

## 19. Acceptance Criteria

The refactor is complete when:

1. A new administrator can follow the documented 15-minute architecture path.
2. `config/production.toml` is the sole deployment entry point.
3. Invalid configuration cannot replace a healthy runtime.
4. Triggered mode preserves current production behavior.
5. Realtime mode follows the approved 07:00, 08:00, and 19:00 lifecycle.
6. Immediate and micro-batch dispatch are selectable by configuration.
7. Application and domain modules have no imports from adapter or deployment modules.
8. Concrete production dependencies appear only in composition code.
9. Shared contract tests protect every registered adapter.
10. Existing delivery, checkpoint, state durability, redaction, and Codex validation guarantees remain intact.
11. Adding a new adapter or runtime mode follows the documented extension workflow without changing `ProcessMessagesUseCase`.
12. Generated systemd units are validated before activation and can be rolled back with the previous runtime.
