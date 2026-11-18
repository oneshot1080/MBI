# Kiến trúc hệ thống MBI (MBI System Architecture)

## 1. Local Linux & Container Execution Context (Bối cảnh vận hành hiện hành)

MTI_LOCAL executes natively on a Linux workstation or containerized via Docker Compose at repository root `<repo-root>`. The Starlette ASGI REST API, React Admin Console, and session realtime workers run inside a single Python process. Environment configurations (`.env`), profile configurations, local SQLite databases, and report artifacts reside entirely on the local filesystem. Reading local data does not require remote hosts; outbound Telegram publishing, LLM analysis, and web scraping connect to their respective external network providers.

In the active checkout, profile `mti` is enabled with the `api` analyzer (`ApiAnalysisBackend` / `FallbackAnalysisBackend` via OpenAI-compatible HTTP REST API), while `sni` and `x-mti-news` are disabled by default. All three profile bundles specify `service.mode = "realtime"`. Configuration specifies intent; actual worker health must be verified at runtime.

---

## 2. Phong cách kiến trúc (Architectural Style: Hexagonal / Ports and Adapters)

The codebase is structured as a **Modular Monolith** adhering to the **Ports and Adapters (Hexagonal)** architectural pattern:

```text
       ┌────────────────────────────────────────────────────────┐
       │                      Adapters                          │
       │  TelegramSource  CommandCodeAnalyzer  SQLiteStore UI   │
       └───────────────────────────┬────────────────────────────┘
                                   │ implements
                                   ▼
       ┌────────────────────────────────────────────────────────┐
       │                     Application                        │
       │           Ports, RunDigest, Pipeline, Outbox           │
       └───────────────────────────┬────────────────────────────┘
                                   │ operates on
                                   ▼
       ┌────────────────────────────────────────────────────────┐
       │                        Domain                          │
       │      Message, ObservationFeatures, Incident, Revision   │
       └────────────────────────────────────────────────────────┘
```

- **Domain (`mbi/domain/`)**: Pure business models, incident definitions, and value objects with zero external dependencies.
- **Application (`mbi/application/`)**: Core business workflows (`RunDigest`), analysis pipeline, port definitions (protocols), incident resolution, and outbox orchestration.
- **Adapters (`mbi/adapters/`)**: External integrations converting outside formats and APIs into domain models:
  - Analysis: `CommandCodeAnalysisBackend` (REST API), `CodexCliAnalyzer`, `OpenCodeAnalyzer`, `AgyAnalyzer`, and `FallbackAnalysisBackend` (resilient multi-provider fallback and round-robin).
  - Messaging: Telegram source (`Telethon`) and publisher.
  - State: SQLite operational repository, schema migrations, and JSON artifact writers.
- **Configuration (`mbi/configuration/`)**: Discovery, loading, and strict validation of TOML configuration bundles.
- **Composition (`mbi/composition/`)**: Pure Dependency Injection (DI) Composition Root assembling the runtime object graph.
- **Runtime (`mbi/runtime/`)**: Execution strategies (triggered, realtime), state machines, and the `SessionRealtimeManager`.
- **API (`mbi_api/`)**: Starlette REST API providing the control plane, telemetry endpoints, and persistent administrative job execution via `data/admin/jobs.sqlite`.
- **UI (`ui/frontend/`, `ui/_lib/`)**: React Single Page Application (SPA) compiled to static assets and served by the Starlette API.

---

## 3. Directory Layout & Subsystem Ownership (Cây thư mục và quyền sở hữu)

| Path | Architectural Subsystem & Responsibility |
| --- | --- |
| `start.py` | Application bootstrap and entry point |
| `mbi/local_runtime.py` | Local environment initialization, `.env` loading, workspace readiness verification |
| `config/platform.toml` | Shared platform storage paths under `data/` |
| `config/profiles/<id>/profile.toml` | Profile metadata and enablement flag |
| `config/profiles/<id>/service.toml` | Execution mode (`realtime`), timezone, and dispatch policies |
| `config/profiles/<id>/runtime.toml` | Profile database (`mti-state.sqlite`), work, reports, and lock paths |
| `config/profiles/<id>/components.toml` | Concrete component implementation selectors (analyzer, publisher) |
| `config/profiles/<id>/providers.toml` | Telegram and LLM provider configurations |
| `config/profiles/<id>/rules.toml` | Threat intelligence detection rules, catalogs, and deduplication TTLs |
| `config/profiles/<id>/pipeline.toml` | Pipeline chunk size and message ingestion limits |
| `config/profiles/<id>/resilience.toml` | Timeout, circuit breaker cooldown, and retry policies |
| `config/profiles/<id>/retention.toml` | Artifact and report retention policies |
| `config/profiles/<id>/incidents.toml` | Incident resolution mode (`shadow` / `enforce`), thresholds, and aliases |
| `config/profiles/<id>/schemas/`, `prompts/` | Profile-specific LLM extraction/synthesis schemas and prompts |
| `config/templates/profile/` | Template bundle for scaffolding new profiles |
| `mbi/domain/` | Core business models, incident representations, and vector value objects |
| `mbi/application/` | `RunDigest`, `AnalysisPipeline`, port protocols, `IncidentResolver`, outbox |
| `mbi/configuration/` | TOML bundle discovery, model loading, schema-driven validation |
| `mbi/composition/` | Component registries, builtin builders, `ApplicationFactory` Composition Root |
| `mbi/adapters/` | Implementations for Telegram, Command Code REST / Codex / Agy, SQLite, and reports |
| `mbi/runtime/` | Triggered/realtime execution strategies, state machine, and session management |
| `mbi/cli.py`, `mbi/errors.py` | Command-line interface and structured error taxonomy |
| `mbi/prompts/`, `mbi/schemas/` | Fallback LLM prompt templates and JSON schemas |
| `mbi_api/` | Starlette routes, async job executor, job database (`data/admin/jobs.sqlite`) |
| `ui/frontend/`, `ui/_lib/` | React frontend and backend documentation helpers |
| `scripts/` | Tooling, health checks, setup scripts, and `agent_ops.py` (Incident Curator) |
| `tests/` | Comprehensive test suite (unit, contract, API, runtime, architecture, docs) |
| `mbi/deployment/` | Legacy unit compilers preserved for reference (superseded by Docker) |
| `templates/` | Standard document templates for external report generation |

---

## 4. Lifecycle & Runtime Initialization (Entry point và lifecycle)

1. `start.py` invokes `prepare_local_environment()` in `mbi/local_runtime.py` before importing the web application. Environment variables in `.env` are loaded safely without overriding preexisting system variables.
2. The runtime ensures local directory trees exist under `data/` and sets `MBI_LOCAL_BUNDLE=1`, `MBI_LOCAL_MANUAL_ONLY=1`, and root configuration paths. Missing `.env` is fatal; missing SQLite databases or Telegram sessions trigger warnings without blocking startup.
3. `start.py` sets `MBI_SESSION_REALTIME=1` and binds the server to `127.0.0.1:8501`. `MBI_REALTIME_PROFILES` defaults to `mti`.
4. Starlette application lifespan (`mbi_api/app.py`) instantiates the `SessionRealtimeManager`.
5. The session manager skips disabled profiles, constructs background asyncio tasks for enabled profiles, bootstraps uninitialized checkpoints to the newest channel message, and invokes `app.realtime()`.
6. **Resilience & Backoff**:
   - Recoverable analysis failures (`AnalysisError`, `ValidationError`) transition the worker to `status=degraded`, `reason=analysis_failed` with exponential backoff (starting at 300s up to 3600s) to prevent hammering external LLM endpoints.
   - Large backlogs are throttled by `resilience.max_catch_up_messages`, pausing 30 seconds between chunks with `reason=catch_up_throttled`. Checkpoints never advance past unprocessed messages.
   - Worker status, degradation reasons, and retry timestamps are exposed via `/api/realtime/status`.
7. Endpoint `/health` verifies that the web server is responsive. Worker state must be checked via `/api/realtime/status`.

---

## 5. Domain Modeling & Profile Isolation (Domain và profile isolation)

- `Message`: Raw external input received from sources.
- `ObservationFeatures`: Structured intelligence extracted by LLMs and validated against JSON schemas.
- `Incident`: Durable, deduplicated entity tracking threat actor campaigns and security occurrences across batches.
- `IncidentRevision`: Recorded delta capturing new material facts, confirmations, or manual operator edits.
- `RunManifest`, `Checkpoint`, `DeliveryOutbox`: Operational state ensuring at-least-once ingestion and delivery.

Each profile maintains its own rules, schemas, prompts, LLM analyzer selection, and local SQLite database (`data/<profile>/`). Shared core logic operates exclusively through abstraction ports and policy snapshots.

---

## 6. Composition root và object graph (Composition Root and Object Graph)

The Composition Root is located in `mbi/composition/application.py` and `mbi/composition/builtins.py`. `build_profile_application(profile_id)` reads the profile configuration bundle and resolves concrete adapters via the `ComponentRegistry`:

```text
[components.toml] (analyzer = "fallback")
         │
         ▼
[ComponentRegistry]
         │
         ├─► "commandcode" ──► CommandCodeAnalysisBackend (HTTP REST API, zero binary)
         ├─► "codex"       ──► CodexCliAnalyzer
         ├─► "opencode"    ──► OpenCodeAnalyzer
         ├─► "agy"         ──► AgyAnalyzer
         └─► "fallback"    ──► FallbackAnalysisBackend (multi-model chain / round-robin)
```

- **Zero-Binary LLM Integration**: The `commandcode` adapter interacts directly with the Command Code REST API via `aiohttp.ClientSession`, parsing raw JSON and markdown fences without requiring locally installed CLI binaries.
- **Multi-Model Fallback Engine**: The `fallback` analyzer automatically cascades across primary and secondary models (e.g., `commandcode/claude-3-5-sonnet`, `commandcode/gpt-4o`, `codex/default`) upon HTTP 429 quota exhaustion or transient network errors, observing a 300-second circuit breaker cooldown.

Legacy references like `ProductionConfig` exist for backwards compatibility; local development uses profile-first bundles under `config/profiles/<id>/`.

---

## 7. Configuration Lifecycle (Vòng đời config)

1. **Hierarchy**: Shared platform paths originate in `config/platform.toml`. Operational storage paths come from `config/profiles/<id>/runtime.toml`. Credentials are read from `.env`.
2. **Schema Validation**: Profile configurations are parsed into strongly typed dataclasses and validated before side effects occur.
3. **Immutability & Snapshots**: Every run takes a frozen snapshot of the active policy and rules, hashing it for permanent auditability.
4. **Activation**: Changes to configuration files are applied when workers cycle or when the session restarts.

---

## 8. Realtime & Batch Execution Flows (Luồng realtime và batch thủ công)

```text
Realtime Worker:
SessionRealtimeManager -> Application.realtime -> catch-up -> listen -> dispatch -> RunDigest

Manual Operation:
Console UI / CLI -> Persistent background job -> CLI run --profile -> RunDigest
```

Every execution of `RunDigest` collects granular telemetry into the run manifest and SQLite `runs` table (`telemetry` key), including `codex_invocations`, `analysis_attempts`, `prompt_bytes`, `input_bytes`, `rules_bytes`, `schema_bytes`, `bytes_out`, and `duration_ms`. The Admin Console displays the resource consumption of the most recent execution via `/api/telemetry`.

---

## 9. Analysis Pipeline (Pipeline phân tích)

```text
Raw Messages
    │
    ▼
Sanitize & Chunking
    │
    ▼
LLM Extraction (Rules snapshot, compact schema)
    │
    ▼
Accounting & Schema Validation (Every expected ID must be present)
    │
    ▼
Incident Resolution (Candidate matching, TTL, material fact evaluation)
    │
    ▼
LLM Synthesis / Markdown Rendering (Optional batch reports)
    │
    ▼
Persistence & Outbox Stage
```

LLMs never assign durable incident IDs or make definitive suppression decisions. The `IncidentResolver` is pure deterministic business logic. When uncertain or ambiguous, the pipeline fails open to preserve visibility.

---

## 10. Persistence & Outbox Delivery (Persistence và delivery)

Authoritative operational state resides in local SQLite databases:

| Database / Store | File Path under `<repo-root>` |
| --- | --- |
| MTI Operational Store | `data/mti/state.sqlite` |
| SNI Operational Store | `data/sni/state.sqlite` |
| X MTI Operational Store | `data/x-mti-news/state.sqlite` |
| Administrative Job Store | `data/admin/jobs.sqlite` |
| Sessions, Work, Reports, Locks | `data/<profile>/telegram.session`, `work`, `reports`, `locks` |

The SQLite operational schema includes: `checkpoint`, `runs`, `observations`, `incidents`, `incident_revisions`, `incident_sources`, `rule_policy_snapshots`, `incident_rule_state`, `observation_rule_decisions`, `incident_identities`, `incident_semantic_vectors`, and `delivery_outbox`.

The database adapter enables Write-Ahead Logging (`WAL`), strict foreign keys, and busy timeout handlers. In `RunDigest`, mutations, run records, outbox intents, and checkpoint updates are committed within a **single atomic transaction**. Only after the transaction succeeds does the dispatcher drain the outbox to Telegram and persist delivery receipts.

---

## 11. API, Frontend & Background Jobs (API, UI và jobs)

The Starlette API exposes endpoints for profile inspection, configuration management, rule auditing, incident query/merge/split, and system telemetry.
- **Job Subsystem**: Long-running operations execute asynchronously and log progress to `data/admin/jobs.sqlite`. Switching browser tabs or reloading does not lose execution state.
- **Static Assets**: In development, `start.py` serves pre-built production assets from `ui/frontend/dist`. Frontend hot-reloading is available via Vite on port 5173, which proxies API requests to `http://127.0.0.1:8501`.

---

## 12. Capability Linux kế thừa (Legacy Linux Capability & Containerization)

Host deployment scripts (`deploy.sh`) and bare-metal service templates (`systemd/`) have been retired and superseded by modern containerization via `Dockerfile` and `docker-compose.yml`. 
The legacy compiler in `mbi/deployment/systemd_compiler.py` and `scripts/migrate_mbi_layout.py` represent historical capabilities.

The primary operational runtime uses native Linux execution (`python start.py`) for development and Docker containers for server environments, completely eliminating dependencies on host systemd or root shell deployment scripts.

---

## 13. Security Boundaries & Trust Model (Security và trust boundary)

1. **Local Access Boundary**: The Web Console binds to `127.0.0.1:8501` by default and runs under the privileges of the active unprivileged user.
2. **Untrusted External Data**: Ingested messages from Telegram channels are treated as untrusted external inputs.
3. **Structured Validation**: All LLM outputs must pass strict JSON schema validation and message accounting checks.
4. **Isolated Analyzer Execution**: The Command Code REST API client uses scoped API keys; CLI-based analyzers run in ephemeral, read-only sandboxes without access to user configs or arbitrary networking.
5. **Secret Protection**: API tokens, session files, and local databases remain strictly on the local machine and are excluded from Git.

---

## 14. Incident Supervision & Curation Layer (Agent Ops & Curation)

In addition to the automated fast-path pipeline (Tier 1), the system incorporates an incident supervision and curation layer (Tier 2) powered by `scripts/agent_ops.py`:

- **Objective**: Identify and rectify inevitable LLM misclassifications, fragmented incidents, and inadvertent ingestion of weekly roundup digests.
- **Core Operations**:
  - `scan-duplicates`: Scans recent incidents using CVE overlap and semantic cosine similarity (`TFIDFVectorEncoder`).
  - `merge`: Merges fragmented incident records into a canonical incident (`merge_incidents`), repointing all observations, preserving revisions, updating semantic vectors, and enforcing foreign key integrity.
  - `clean-roundup`: Purges false incidents created from aggregate news roundups, transitioning observations to `excluded` with reason `aggregate_roundup_report`.
  - `health`: Provides instant health checks, checkpoint lag metrics (`max_observed_message_id - last_processed_message_id`), and database validation formatted for both human and agent consumption (`--json`).
