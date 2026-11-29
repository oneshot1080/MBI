# Đặc tả Incident Registry và loại trùng xuyên batch (Incident Registry and Cross-Batch Deduplication Specification)

## 1. Local Execution Scope (Phạm vi vận hành)

The authoritative Incident Registry resides in local SQLite operational databases located at `<repo-root>/data/<profile>/` (default repository root `<repo-root>`), with independent database files for `mti`, `sni`, and `x-mti-news`. In active checkout, only `mti` is enabled. The configured incident mode does not imply a running listener; process health must be checked via the runtime status API.

- `Message`: Raw input message received from an external source channel.
- `Observation`: Structured intelligence features and claims extracted from a message.
- `Incident`: Durable, deduplicated entity tracking threat campaigns across sources and batch executions.
- `IncidentRevision`: Recorded delta capturing new material facts, authoritative confirmations, or manual operator interventions.

The registry is an append-only, durable state store—not an ephemeral cache that can be pruned at will.

---

## 2. Quyết định và matching hiện tại (Classification Decisions and Candidate Matching)

| Decision | Behavioral Contract & Persistence Action |
| --- | --- |
| `new_incident` | Creates a new durable incident entity, primary revision, and identity index |
| `material_update` | Policy-permitted new facts detected; records a new revision and updates current facts |
| `duplicate_observation` | Persists observation and source link; suppresses publication if enforcement is enabled |
| `authoritative_confirmation` | Configured authoritative domain confirms incident; records confirmation revision |
| `uncertain` | Resolution is ambiguous; fails open to ensure visibility without discarding messages |
| `excluded` | Observation is deliberately dropped (Stage-1 gatekeeper or non-security noise); persisted with a reason code such as `gatekeeper_filtered` or `non_security_noise` |

Detection rules define `identity_fields`, `ttl_hours`, `material_fact_types`, and `authoritative_sources`. Policy snapshots are hashed and stored for auditing. When multiple rules match, the engine selects a primary owner incident while preserving all individual rule decisions.

### 2.1 Identity Matching

Identity keys are normalized strings. Exact CVE overlaps receive a heuristic confidence score of 1.0, related vulnerability overlaps 0.99, and secondary entity branches receive lower fixed weights. These scores represent deterministic heuristic ranks rather than statistical probabilities.

Candidates are queried through identity lookup tables and JSON rule states, with substring matching and semantic fallback when no rules match. The candidate search limit is 50. Candidate limits do not represent the entirety of historical state, and the resolver does not merge records solely based on semantic similarity.

### 2.2 Time-to-Live (TTL)

Deduplication TTL is calculated from the incident's `last_seen` timestamp based on observation times. Duplicate observations refresh `last_seen`. When the TTL window elapses, subsequent observations instantiate a new incident entity. Static CVE identifiers do not bypass finite TTL windows. TTL is a correlation window, not a data retention policy.

### 2.3 Material Fact Deltas

Fact keys are represented as `(type, value, claim_status)` tuples following baseline normalization. Newly observed allowlisted facts generate a new revision and are merged into current incident facts. If a rule defines an empty material fact allowlist, new facts do not trigger material revisions.

### 2.4 Source Authority

Source domains are validated against `authoritative_sources`, including configured subdomains. LLM source role labels are treated as untrusted hints rather than definitive authorities. All raw evidence and roles are persisted for auditability.

---

## 3. Realtime & Batch Ingestion Workflow (Luồng thực tế)

```text
Message Ingestion -> Feature Extraction & Rule Matching
  -> Candidate Retrieval & IncidentResolver
  -> Mutation Plans & Report Projection
  -> Local Markdown Artifacts (if requested)
  -> SQLite Atomic Transaction:
       observation + incident + revision + source + rule decisions + run + outbox + checkpoint
  -> Outbox Drainage -> Telegram Delivery Receipts
```

Candidate retrieval or resolver exceptions default to `uncertain` to ensure visibility. Messages lacking structured observations still complete accounting validation.

---

## 4. Domain Model & Protocol Contracts (Domain/contract)

- `ObservationFeatures`: Identifiers, threat actors, malware, victims, targeted vendors/products, event timestamps, facts, exploitation status, source roles, confidence, matched rule IDs, and rule identity mappings.
- Ports are defined in `mbi/application/incident_ports.py`. Analyzers do not directly access the registry or mint incident IDs; JSON schemas, prompts, and application validators govern payload validity.

---

## 5. Persistence & Schema Architecture (Persistence)

The operational database implements Schema Version 7 (`mbi/adapters/state/sqlite_schema.py`). Core registry tables include:

| Table Name | Operational Responsibility |
| --- | --- |
| `checkpoint` | Latest durably committed source message position |
| `runs` | Manifest of batch runs and execution metrics |
| `observations` | Extracted intelligence features, decisions, and audit metadata |
| `incidents` | Incident entity identities, current facts, and first/last seen timestamps |
| `incident_revisions` | Historical fact deltas, confirmations, and operator edits |
| `incident_sources` | Ingested source message links, URLs, and source roles |
| `rule_policy_snapshots` | Immutable JSON rule snapshots indexed by SHA256 hash |
| `incident_rule_state` | Rule identity mappings and lifecycle states |
| `observation_rule_decisions` | Granular decisions mapped per message, rule, and policy snapshot |
| `incident_identities` | Identity lookup index for fast candidate retrieval |
| `incident_semantic_vectors` | Text representations and vector embeddings for semantic search |
| `delivery_outbox` | Delivery intents and summary/document receipt tracking |
| `incident_operations` | Audit log of manual administrative actions (merge, split) |
| `incident_redirects` | Permanent redirect pointers for merged secondary incidents |

The SQLite adapter enables Write-Ahead Logging (`WAL`), strict foreign keys, and busy timeout handlers. `jobs.sqlite` is maintained separately from operational incident transactions.

---

## 6. Administration, Audit & Curation (Quản trị/audit)

### 6.1 Querying & Inspection

The Web UI provides profile filters, severity selectors, and deep inspection links. The CLI provides `incident-status`, `incident-show`, and `incident-explain`. Always query local databases with `mode=ro`.

### 6.2 Merging and Splitting Incidents

The Web API and CLI provide previewable, version-controlled incident manipulation (`mbi/adapters/state/incident_management.py` and `incident_workflow.py`):
- `merge`: Re-links all observations to a canonical incident, unions facts and identities, creates redirect records, and indexes combined semantic vectors.
- `split`: Extracts selected observations into a newly minted incident record.
- Every operation records an audit entry with the operator identity, reason, timestamp, and pre/post state snapshots.
- Dedicated Chat-Ops operations are automated via `scripts/agent_ops.py` (e.g., `scan-duplicates`, `merge`, `clean-roundup`).

### 6.3 Semantic Indexing

The registry stores text and vector embeddings directly in SQLite, computing cosine similarity via in-memory vector routines. It does not rely on a standalone external vector database.

### 6.7 Reporting và vận hành (Operational Reporting and Metrics)

The system records operational counters: total input messages, analyzed messages, new incidents, material updates, authoritative confirmations, duplicates, and uncertain classifications. Pagination and result limits protect memory performance. Deduplication suppression must be verified against audit decisions, snapshots, and evidence. Never hardcode dynamic incident counts into documentation.

---

## 7. Deferred Capabilities (Thiết kế chưa là hiện trạng)

Conceptual proposals such as standalone canonical key verifiers or complex graph campaign taxonomies are deferred. Current operations rely on Schema Version 7.

---

## 8. State Backup & Migration (Backup/migration)

Refer to the [Operations Runbook](operations-runbook.md). Back up databases using the online SQLite backup API or copy snapshots while writer processes are halted. Never maintain dual JSON and SQLite authorities simultaneously.

---

## 9. Shadow vs. Enforce Deployment Modes (Shadow/enforce trong local)

Configured per profile in `incidents.toml`:
- `shadow`: Ingests and records deduplication decisions in the audit trail without suppressing outbound reports.
- `enforce`: Enforces suppression, updating incident entities and delivery outbox projections.

---

## 10. Tiêu chí kiểm chứng (Verification & Acceptance Criteria)

1. **Deterministic Matching**: Known identities within their active TTL window match correctly; newly observed allowlisted facts generate revisions.
2. **Fail-Open Visibility**: Ambiguity or candidate retrieval errors never discard or drop source messages.
3. **Atomic Durability**: Partial mutations are never committed; checkpoint advancement occurs strictly with mutation persistence.
4. **Receipt Tracking**: Outbox delivery receipts are tracked independently from checkpoint advancement.
5. **Auditable Decisions**: Every classification decision can be explained by policy snapshots, match reasons, and evidentiary facts.
6. **Integrity Enforcement**: Merges and splits preserve foreign key integrity, generate redirects, and update semantic search vectors.
