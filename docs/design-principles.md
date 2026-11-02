# Nguyên lý và tư duy thiết kế (System Design Principles & Patterns)

Scope: MTI_LOCAL executes on a Windows development workstation at repository root `<repo-root>` (e.g., `D:/MTI_LOCAL`) for local development, and via Docker containerization for deployment.

This document articulates **why** the codebase is structured as it is. It connects design principles and patterns to concrete architectural decisions, trade-offs, and boundary violation indicators.

---

## 1. Architectural Intent (Ý định của người thiết kế)

MBI (MB Intelligence) processes cyber threat intelligence and monitors critical service channels using LLMs, publishing findings to external Telegram channels. The primary technical risks do not stem from complex algorithmic calculations, but rather:
- Silently dropping or losing raw input messages;
- Prematurely recording delivery success before state is committed;
- Configuration modifications inadvertently triggering erroneous dispatching;
- LLM outputs adhering to JSON syntax while violating message accounting;
- External vendor tooling or providers coupling business logic into the core;
- New developers unable to identify the single source of truth.

Design priorities are strictly ordered:
1. **Zero Message Loss & Full Traceability**: Never discard raw inputs; maintain comprehensive auditability.
2. **Centralized, Fail-Fast Configuration**: Validate configurations before executing side effects.
3. **Provider-Agnostic Core**: Keep domain and application logic isolated from external APIs.
4. **Local Modifications with Observable Blast Radius**: Maintain clear module boundaries so changes have localized impact.
5. **Controlled Local Operations**: Provide structured, safe mechanisms for operational side effects and disaster recovery.
6. **Development Velocity via Clear Boundaries**: Favor clean, explicit interfaces over bypassing validation rules.

> [!IMPORTANT]
> Exactly-once delivery cannot be guaranteed across distributed network boundaries (Telegram API and local persistence). The system intentionally embraces **at-least-once** delivery: an auditable duplicate is vastly preferable to an unrecoverable dropped message.

---

## 2. Single Source of Truth Principle (Nguyên lý “một nguồn chân lý”)

Each category of system decision has exactly one authoritative owner:

| Decision Domain | Authoritative Owner |
| --- | --- |
| Execution mode, schedule, timezone | `config/profiles/<id>/service.toml` |
| Component implementation resolution | `config/profiles/<id>/components.toml` + `ComponentRegistry` |
| Provider settings, model selection, secret paths | `config/profiles/<id>/providers.toml` + environment allowlist |
| Detection rules, deduplication TTLs | `config/profiles/<id>/rules.toml` |
| Batch transaction ordering & boundaries | `RunDigest.execute()` |
| Message accounting contract | JSON schemas + `application/stages.py` |
| Dependency injection wiring | `mbi/composition/` |
| Windows in-session worker lifecycle | `start.py` + API lifespan + `SessionRealtimeManager` |
| Committed source position | Checkpoint repository in SQLite |
| Run manifests & telemetry | Runs repository in SQLite |

When a decision exists in two places, manual synchronization becomes necessary, leading to architectural drift.

---

## 3. Clean Code in MTI (Clean Code được hiểu như thế nào)

Clean Code is not measured by arbitrary line counts or unnecessary class hierarchies. In MTI, it means:
- Naming reflects core business concepts: `Checkpoint`, `DeliveryReceipt`, `RunManifest`.
- Functions possess a single, primary reason to change.
- Side effects reside strictly at system boundaries in explicit, deterministic order.
- Critical data structures use typed dataclasses rather than untyped dictionaries.
- Exceptions map into a standardized, predictable error taxonomy.
- Callers read operational intent without needing transport details.
- Comments explain **why** a constraint exists, not merely reiterating code syntax.
- Code deduplication is applied only when two code paths genuinely share the exact same domain concept.

Example of explicit transactional ordering in `RunDigest`:

```python
with store.transaction() as unit:
    # Stage mutations, run manifest, outbox intents, and checkpoint atomically.
    unit.checkpoints.put(checkpoint)
    unit.commit()
# Draining happens exclusively after successful database commit:
await dispatcher.drain()
```

---

## 4. SOLID trong codebase (SOLID Implementation in the Codebase)

### 4.1 Single Responsibility Principle

A module or class should have one, and only one, reason to change:

| Component | Legitimate Reason to Change |
| --- | --- |
| `RunDigest` | Business orchestration workflow of a batch execution changes |
| `AnalysisPipeline` | Pipeline stages or message accounting policies change |
| `CommandCodeAnalysisBackend` | Command Code REST API communication or payload mapping changes |
| `CodexCliAnalyzer` | Codex CLI invocation or parameter mapping changes |
| `TelegramMessageSource` | Telegram client library (`Telethon`) or channel ingestion changes |
| `TelegramReportPublisher` | Outbound Telegram Bot publication formatting changes |
| `SQLiteOperationalStore` | Persistence mechanisms for checkpoints, incidents, or outbox change |
| `SessionRealtimeManager` | Lifecycle, startup, retry, or cancellation of profile workers change |
| `ApplicationFactory` | Composition and object graph wiring change |

Violation indicators:
- An adapter deciding which messages are significant.
- A renderer attempting to commit checkpoints.
- A CLI command directly instantiating HTTP sessions or Telegram clients.
- Configuration loaders executing network requests.

### 4.2 Open/Closed Principle

The core domain and application layers are open for extension via ports and component registries, but closed for modification:

```text
config/profiles/<id>/components.toml (analyzer = "new-provider")
       │
       ▼
registry.analyzers.register("new-provider", builder)
       │
       ▼
ApplicationFactory resolves Analyzer implementation
       │
       ▼
RunDigest invokes Analyzer.extract() / synthesize() via Port protocol
```

Adding a new analyzer does not require modifying `RunDigest`, renderers, publishers, or message sources. However, OCP does not mean pipeline stages should be dynamically pluggable at runtime; the pipeline execution sequence is deliberately fixed to guarantee auditability.

### 4.3 Liskov Substitution Principle

Every port implementation must honor semantic contracts, not merely match method signatures:
- `MessageSource.fetch_after(cp)` must only return messages with IDs greater than the checkpoint.
- `ReportPublisher.publish()` must only return a receipt when all required messages have been transmitted.
- `CheckpointStore.commit()` must never regress a checkpoint backward in time.
- `Analyzer` implementations must account for all expected message IDs without silently dropping unparsed entries.
- `ReportStore.write()` must return a valid path to a persisted file.

Contract test suites in `tests/contracts/` verify behavioral substitutability.

### 4.4 Interface Segregation Principle

Ports are segmented into focused protocols based on specific capabilities:
- Batch runs require `MessageSource`.
- Realtime streaming requires `RealtimeMessageSource`.
- Sampling tools require `RecentMessageSource`.
- Unread counters require `UnreadMessageSource`.

Test doubles and batch providers are never forced to implement unused realtime streaming methods.

### 4.5 Dependency Inversion Principle

High-level application modules depend on abstractions (Protocols), while low-level adapters depend on those same abstractions. `RunDigestDependencies` receives ports; it never imports Telegram, HTTP libraries, or filesystem adapters directly. Concrete implementations are bound exclusively in `mbi/composition/builtins.py`.

DIP ensures:
- Domain workflows can be verified using fast, lightweight test doubles.
- Providers can be substituted without altering database transaction invariants.
- Object graphs are visible from constructors without hidden service locators.

---

## 5. Các design pattern đang dùng (Design Patterns in Active Use)

### 5.1 Ports and Adapters (Hexagonal Architecture)

- **Problem**: External interfaces (Telegram, Command Code REST API, Codex CLI, SQLite) evolve frequently, while core threat intelligence workflows must remain stable.
- **Solution**: Declare abstract protocols in `application/`, implement adapters in `adapters/`, and wire them at the Composition Root.
- **Trade-off**: Requires explicit type definitions and wiring boilerplate, reserved for genuine system boundaries.

### 5.2 Strategy

- **Applied to**: `TriggeredRuntime` vs. `RealtimeRuntime`, `ImmediateDispatchPolicy` vs. `MicroBatchDispatchPolicy`, and `PriorityFallbackStrategy` vs. `RoundRobinStrategy`.
- **Intent**: Allow runtime execution modes, dispatch mechanisms, and multi-model fallback behaviors to vary independently of `RunDigest`.

### 5.3 Factory + Registry

- **Applied to**: `ApplicationFactory`, `ComponentRegistry`, and `NamedRegistry`.
- **Intent**: Centralize object creation and enable adding implementations via validated string identifiers.
- **Rules**: Registries are local, immutable objects rather than mutable global singletons. Duplicate keys fail fast during initialization.

### 5.4 Repository

- **Applied to**: SQLite operational repositories for checkpoints, runs, observations, incidents, and outbox intents.
- **Intent**: High-level application code speaks in domain concepts (`commit`, `record_run`, `find_candidates`) rather than raw SQL or filesystem calls.

### 5.5 Decorator

- **Applied to**: `RetryingAnalysisBackend` wrapping analysis backends, and logging wrappers around publishers.
- **Intent**: Cross-cutting concerns such as retries, metrics, and logging are applied without modifying core analyzer or publisher logic.

### 5.6 State Machine

- **Applied to**: Realtime worker lifecycle and outbox delivery states.
- **Intent**: Prevent invalid operations (e.g., flushing or closing connections) from uninitialized or terminating states.

### 5.7 Policy Object and Value Object

`AnalysisPolicy`, `BatchWindow`, `Checkpoint`, and `DeliveryReceipt` encapsulate immutable data. They make policies explicit and easily hashable for auditability without serving as service locators.

### 5.8 Template Method (Use Case Level)

`RunDigest.execute()` defines the invariant skeleton of a batch execution, delegating specific transformations to configured ports.

### 5.9 Purposeful Null Object

`ImmediateDispatchPolicy.flush()` returns an empty tuple with `flush_interval = None`, allowing runtime dispatchers to operate cleanly without conditional `if policy_name` checks.

### 5.10 Composition Root

`mbi/composition/application.py` and `mbi/composition/builtins.py` represent the sole location where the concrete object graph is assembled. The Composition Root is explicitly permitted to depend on both abstractions and concrete implementations.

---

## 6. Config-Driven vs. Code Boundaries (Config-driven không có nghĩa “mọi thứ là config”)

Place decisions in configuration when:
- Operators need to customize behavior across profiles.
- The parameter is a policy choice rather than an algorithmic invariant.
- The value can be strictly validated prior to runtime execution.

Keep decisions in code when:
- It represents an operational transaction sequence (e.g., committing outbox intents before draining).
- It forms a security boundary (e.g., environment variable allowlists).
- Making it configurable would transform compile-time safety into runtime failures.

---

## 7. Error Taxonomy & Exception Boundaries (Thiết kế lỗi)

Exceptions are partitioned by system boundary:

| Exception Class | Exit Code | Responsible Subsystem |
| --- | ---: | --- |
| `ConfigError` | 10 | Configuration loading and validation |
| `StateError` | 20 | SQLite operations, locks, and recovery |
| `SourceError` | 30 | Telegram connection and network ingestion |
| `AnalysisError` | 40 | LLM communication, schema compliance, fallback limits |
| `ValidationError` | 50 | Internal application contracts and accounting |
| `DeliveryError` | 60 | Outbound Telegram dispatching |
| Lock Held | 75 | Exclusive execution locks |
| Unclassified Error | 1 | Unhandled system exceptions |

Adapters convert third-party exceptions into this taxonomy and sanitize sensitive secrets before propagating errors.

---

## 8. Durability, Ordering & Consistency (Thiết kế consistency và durability)

### Checkpoint Semantics
- Represents durably committed source position, not merely attempted message reads.
- Monotonically advances; updates require exclusive locks.
- Committed within the same atomic transaction as incident mutations and outbox intents.

### Run Locks
Exclusive locks encompass the entire batch execution to prevent concurrent workers from processing identical checkpoints.

### Delivery & Outbox
Telegram dispatching occurs outside the SQLite transaction. The operational pipeline commits mutations, run records, outbox intents, and the checkpoint first. Once committed, the outbox dispatcher drains pending messages and persists delivery receipts.

---

## 9. Security & Defense in Depth (Thiết kế bảo mật)

- Ingested messages are treated as untrusted external inputs.
- Prompts originate exclusively from verified profile bundles or shared fallbacks.
- CLI analyzers execute inside ephemeral, read-only sandboxes with strict environment allowlists; HTTP analyzers use dedicated API tokens.
- Secret tokens and credentials are excluded from logging, artifacts, and version control.
- Web Console binds exclusively to `127.0.0.1:8501`.

---

## 10. Prohibited Anti-Patterns (Anti-pattern bị cấm)

1. Mutable global service locators or registries.
2. Scattered `os.environ` access outside configuration loaders.
3. Passing untyped primitives across domain layers instead of value objects.
4. Adapters making independent decisions regarding detection rules or checkpoints.
5. Relaxing schema validators to accept LLM output with missing message IDs.
6. Silently catching generic `Exception` without recording failures.
7. Committing checkpoints outside the atomic operational transaction.
8. Modifying SQLite files directly with text editors or deleting databases to bypass provider errors.
9. Duplicating code paths between triggered batch runs and realtime listeners instead of sharing `RunDigest`.

---

## 11. Schema-Driven Configuration (Schema-driven configuration)

The Web Configuration UI serves as an adapter for the underlying configuration models rather than defining its own business rules. TOML files and loader dataclasses remain the authoritative source of truth.

- A unified `ConfigFieldEditor` renders all TOML configuration files.
- Component options are dynamically queried from `ComponentRegistry` rather than hardcoded in React.
- Profile-scoped isolation prevents configuration keys of one profile from appearing in another.
