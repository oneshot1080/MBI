# Incident Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ghi nhớ sự việc xuyên batch, không báo lặp khi không có dữ kiện mới, chỉ báo material delta, và giữ mọi quyết định suppression có thể kiểm toán.

**Architecture:** Codex chỉ trích xuất `ObservationFeatures`; application resolver quyết định identity và material delta bằng evidence cùng policy typed. SQLite trở thành operational store duy nhất và commit checkpoint, incident mutations, run state, cùng delivery outbox trong một transaction; rollout đi qua state foundation, shadow, rồi enforce.

**Tech Stack:** Python 3.12, stdlib `sqlite3`, asyncio, aiohttp, jsonschema, pytest, Ruff, mypy strict, TOML config v2, systemd.

## Global Constraints

- Mọi uncertainty hoặc resolver failure phải fail-open; không được làm mất message.
- Không dual-write JSON và SQLite sau activation.
- Codex không cấp `incident_id`, không quyết định suppression và không truy cập store.
- CVE/advisory không có TTL cứng; attack/breach/ransomware dùng 90 ngày; campaign/malware activity dùng 180 ngày; generic event dùng 30 ngày.
- Exact URL/content hash chỉ deduplicate cùng source observation, không tự merge hai incident khác nguồn.
- Shadow mode không được thay đổi report projection hiện tại.
- Enforce chỉ suppress decision có identity confidence và no-material-delta confidence vượt threshold typed.
- Checkpoint, incident mutations, run state và outbox item phải commit nguyên tử.
- Runtime phải drain pending outbox trước khi nhận batch mới.
- Mọi task dùng test đỏ trước implementation và giữ `uv run python scripts/validate_quality.py` xanh.

---

## File Structure

- `mti_digest/domain/incidents.py`: immutable incident, observation, revision, decision và outbox values.
- `mti_digest/application/incident_ports.py`: candidate query, repositories và operational unit-of-work protocols.
- `mti_digest/application/incidents.py`: identity matching, TTL và material-delta resolver thuần.
- `mti_digest/application/outbox.py`: drain/retry summary và document theo receipt bền vững.
- `mti_digest/adapters/state/sqlite_schema.py`: schema version và migration DDL.
- `mti_digest/adapters/state/sqlite_store.py`: SQLite repositories và transaction owner.
- `mti_digest/adapters/state/sqlite_migration.py`: import JSON checkpoint/manifests cũ, validation và activation.
- `mti_digest/adapters/analysis/codex.py`: transport mapping cho extraction contract mới, không correlation.
- `mti_digest/application/run_digest.py`: stage observation/decision/report/outbox trong một unit of work.
- `mti_digest/adapters/report/markdown.py`: shadow counters và enforce projection.
- `config/incidents.toml`: rollout mode, authority, thresholds và TTL typed.

---

### Task 1: Define Incident Domain and Typed Policy

**Files:**
- Create: `mti_digest/domain/incidents.py`
- Modify: `mti_digest/domain/models.py`
- Modify: `mti_digest/configuration/models.py`
- Modify: `mti_digest/configuration/loader.py`
- Modify: `config/production.toml`
- Create: `config/incidents.toml`
- Test: `tests/domain/test_incidents.py`
- Test: `tests/test_configuration.py`

**Interfaces:**
- Consumes: existing `Message`, `JsonValue`, frozen configuration model conventions.
- Produces: `ObservationFact`, `ObservationFeatures`, `AuthorityClassification`, `Observation`, `Incident`, `IncidentRevision`, `IncidentDecision`, `IncidentMutationPlan`, `IncidentCounts`, `DeliveryOutboxItem`, `IncidentPolicyConfig`.

- [ ] **Step 1: Write failing immutable-domain tests**

```python
def test_observation_features_are_provider_neutral_and_immutable() -> None:
    fact = ObservationFact("exfiltration", "200 GB", "confirmed", ("message:42",))
    features = ObservationFeatures(
        message_id=42,
        event_type="breach",
        identifiers=(),
        actors=("xyz",),
        malware=(),
        victims=("acme",),
        vendors_products=(),
        event_time=datetime(2026, 8, 25, tzinfo=UTC),
        facts=(fact,),
        impact=("exfiltration",),
        exploitation=(),
        source_role="news",
        confidence=0.92,
    )
    assert features.facts == (fact,)
    with pytest.raises(FrozenInstanceError):
        features.confidence = 0.1


def test_incident_policy_uses_approved_lifecycle_ttls() -> None:
    policy = IncidentPolicyConfig.defaults()
    assert policy.attack_ttl_days == 90
    assert policy.campaign_ttl_days == 180
    assert policy.generic_ttl_days == 30
    assert policy.stable_identifier_ttl_days is None
```

- [ ] **Step 2: Run the tests and verify RED**

Run: `uv run pytest tests/domain/test_incidents.py tests/test_configuration.py -q`

Expected: import failure for `mti_digest.domain.incidents` and missing `incidents` config responsibility.

- [ ] **Step 3: Add exact domain and config contracts**

```python
IncidentDecisionKind = Literal[
    "new_incident",
    "material_update",
    "duplicate_observation",
    "authoritative_confirmation",
    "uncertain",
]
IncidentMode = Literal["shadow", "enforce"]


@dataclass(frozen=True, slots=True)
class ObservationFact:
    type: str
    value: str
    claim_status: str
    evidence: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ObservationFeatures:
    message_id: int
    event_type: str
    identifiers: tuple[str, ...]
    actors: tuple[str, ...]
    malware: tuple[str, ...]
    victims: tuple[str, ...]
    vendors_products: tuple[str, ...]
    event_time: datetime | None
    facts: tuple[ObservationFact, ...]
    impact: tuple[str, ...]
    exploitation: tuple[str, ...]
    source_role: str
    confidence: float


@dataclass(frozen=True, slots=True)
class AuthorityClassification:
    source_role: str
    is_authoritative: bool
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Observation:
    message_id: int
    canonical_url: str | None
    content_hash: str
    features: ObservationFeatures


@dataclass(frozen=True, slots=True)
class Incident:
    incident_id: str
    event_type: str
    first_seen_at: datetime
    last_seen_at: datetime
    identity_keys: tuple[str, ...]
    current_facts: tuple[ObservationFact, ...]


@dataclass(frozen=True, slots=True)
class IncidentRevision:
    revision_id: str
    incident_id: str
    observed_at: datetime
    source_message_id: int
    material_facts: tuple[ObservationFact, ...]


@dataclass(frozen=True, slots=True)
class IncidentDecision:
    kind: IncidentDecisionKind
    incident_id: str | None
    candidate_ids: tuple[str, ...]
    reason_codes: tuple[str, ...]
    identity_confidence: float
    material_facts: tuple[ObservationFact, ...]


@dataclass(frozen=True, slots=True)
class IncidentMutationPlan:
    observation: Observation
    decision: IncidentDecision
    incident: Incident | None
    revision: IncidentRevision | None


@dataclass(frozen=True, slots=True)
class IncidentCounts:
    input_messages: int = 0
    pre_filter_exact_duplicates: int = 0
    codex_analyzed: int = 0
    new_incidents: int = 0
    material_updates: int = 0
    authoritative_confirmations: int = 0
    duplicate_observations: int = 0
    uncertain_observations: int = 0


@dataclass(frozen=True, slots=True)
class DeliveryOutboxItem:
    delivery_id: str
    run_id: str
    report_path: Path
    summary_payload: str
    summary_message_id: int | None = None
    document_message_id: int | None = None
    status: str = "pending"
    last_error: str | None = None


@dataclass(frozen=True, slots=True)
class IncidentPolicyConfig:
    mode: IncidentMode
    identity_threshold: float
    duplicate_threshold: float
    attack_ttl_days: int
    campaign_ttl_days: int
    generic_ttl_days: int
    stable_identifier_ttl_days: None
    authoritative_sources: tuple[str, ...]
    material_fact_types: tuple[str, ...]
    entity_aliases: Mapping[str, str]

    @classmethod
    def defaults(cls) -> IncidentPolicyConfig:
        return cls(
            mode="shadow",
            identity_threshold=0.95,
            duplicate_threshold=0.98,
            attack_ttl_days=90,
            campaign_ttl_days=180,
            generic_ttl_days=30,
            stable_identifier_ttl_days=None,
            authoritative_sources=("cisa.gov", "cert.gov.vn"),
            material_fact_types=(
                "public_poc",
                "kev",
                "active_exploitation",
                "patch_workaround",
                "new_victim_product",
                "exfiltration_leak",
                "scope_impact",
                "attribution_ioc_ttp",
                "recovery_status",
                "authoritative_confirmation",
            ),
            entity_aliases=MappingProxyType({}),
        )
```

`config/incidents.toml` starts in shadow mode:

```toml
[incidents]
mode = "shadow"
identity_threshold = 0.95
duplicate_threshold = 0.98
attack_ttl_days = 90
campaign_ttl_days = 180
generic_ttl_days = 30
authoritative_sources = ["cisa.gov", "cert.gov.vn"]
material_fact_types = [
  "public_poc",
  "kev",
  "active_exploitation",
  "patch_workaround",
  "new_victim_product",
  "exfiltration_leak",
  "scope_impact",
  "attribution_ioc_ttp",
  "recovery_status",
  "authoritative_confirmation",
]

[incidents.entity_aliases]
"lockbit 3.0" = "lockbit"
```

- [ ] **Step 4: Validate constraints in the loader**

Reject unknown keys, thresholds outside `[0, 1]`, TTL values that are not strict TOML integers or are below `1`, duplicate authority/material entries, alias cycles, and unsupported mode with full paths such as `incidents.attack_ttl_days`. Alias values come only from trusted config and the bundle hash provides provenance; observations never auto-create aliases.

- [ ] **Step 5: Run focused and type gates**

Run: `uv run pytest tests/domain/test_incidents.py tests/test_configuration.py -q`

Run: `uv run mypy mti_digest/domain mti_digest/configuration`

Expected: all pass.

- [ ] **Step 6: Commit the domain slice**

```bash
git add mti_digest/domain mti_digest/configuration config tests/domain/test_incidents.py tests/test_configuration.py
git commit -m "feat: define incident domain and policy"
```

---

### Task 2: Build the SQLite Operational Store

**Files:**
- Create: `mti_digest/application/incident_ports.py`
- Create: `mti_digest/adapters/state/sqlite_schema.py`
- Create: `mti_digest/adapters/state/sqlite_store.py`
- Create: `tests/contracts/test_sqlite_operational_store.py`
- Modify: `tests/architecture/test_dependency_rules.py`

**Interfaces:**
- Consumes: Task 1 incident values, existing `Checkpoint` and `RunManifest`.
- Produces: `OperationalStore`, `OperationalUnitOfWork`, `SQLiteOperationalStore`, schema version `1`.

- [ ] **Step 1: Write failing store contract tests**

```python
def test_unit_of_work_commits_checkpoint_incident_run_and_outbox_atomically(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with store.transaction() as uow:
        uow.checkpoints.put(Checkpoint(42))
        uow.runs.put(_manifest("run-1"))
        uow.incidents.create(_incident("incident-1"))
        uow.outbox.enqueue(_outbox("delivery-1", "run-1"))
        uow.commit()
    assert store.checkpoints.load_required() == Checkpoint(42)
    assert store.incidents.get("incident-1") is not None
    assert store.outbox.get("delivery-1") is not None


def test_unit_of_work_rolls_back_every_capability_on_failure(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / "mti-state.sqlite")
    store.initialize()
    with pytest.raises(RuntimeError):
        with store.transaction() as uow:
            uow.checkpoints.put(Checkpoint(42))
            uow.incidents.create(_incident("incident-1"))
            raise RuntimeError("stop")
    assert store.checkpoints.load() is None
    assert store.incidents.get("incident-1") is None
```

- [ ] **Step 2: Run the contract tests and verify RED**

Run: `uv run pytest tests/contracts/test_sqlite_operational_store.py -q`

Expected: missing SQLite store and ports.

- [ ] **Step 3: Define application-owned persistence protocols**

```python
class TransactionCheckpointRepository(Protocol):
    def load(self) -> Checkpoint | None: ...
    def load_required(self) -> Checkpoint: ...
    def put(self, checkpoint: Checkpoint) -> None: ...


class RunRepository(Protocol):
    def get(self, run_id: str) -> RunManifest | None: ...
    def put(self, manifest: RunManifest) -> None: ...


class IncidentRepository(Protocol):
    def candidates(self, features: ObservationFeatures, as_of: datetime) -> tuple[Incident, ...]: ...
    def get(self, incident_id: str) -> Incident | None: ...
    def create(self, incident: Incident) -> None: ...
    def add_revision(self, revision: IncidentRevision) -> None: ...
    def add_observation(self, incident_id: str | None, observation: Observation) -> None: ...


class DeliveryOutboxRepository(Protocol):
    def get(self, delivery_id: str) -> DeliveryOutboxItem | None: ...
    def pending(self, limit: int = 50) -> tuple[DeliveryOutboxItem, ...]: ...
    def enqueue(self, item: DeliveryOutboxItem) -> None: ...
    def record_summary(self, delivery_id: str, message_id: int) -> None: ...
    def record_document(self, delivery_id: str, message_id: int) -> None: ...
    def record_error(self, delivery_id: str, detail: str, *, ambiguous: bool) -> None: ...


class OperationalUnitOfWork(Protocol):
    checkpoints: TransactionCheckpointRepository
    runs: RunRepository
    incidents: IncidentRepository
    outbox: DeliveryOutboxRepository
    def commit(self) -> None: ...
    def rollback(self) -> None: ...


class OperationalStore(Protocol):
    checkpoints: TransactionCheckpointRepository
    incidents: IncidentRepository
    outbox: DeliveryOutboxRepository
    def transaction(self) -> ContextManager[OperationalUnitOfWork]: ...
```

- [ ] **Step 4: Create schema version 1**

```sql
PRAGMA foreign_keys = ON;
CREATE TABLE schema_metadata(version INTEGER NOT NULL);
CREATE TABLE checkpoint(singleton INTEGER PRIMARY KEY CHECK(singleton = 1), message_id INTEGER NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE runs(run_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE incidents(incident_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, identity_json TEXT NOT NULL, current_facts_json TEXT NOT NULL);
CREATE TABLE observations(message_id INTEGER PRIMARY KEY, incident_id TEXT, features_json TEXT NOT NULL, decision TEXT NOT NULL, audit_json TEXT NOT NULL, FOREIGN KEY(incident_id) REFERENCES incidents(incident_id));
CREATE TABLE incident_revisions(revision_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL, observed_at TEXT NOT NULL, material_facts_json TEXT NOT NULL, source_message_id INTEGER NOT NULL, FOREIGN KEY(incident_id) REFERENCES incidents(incident_id));
CREATE TABLE incident_sources(incident_id TEXT NOT NULL, message_id INTEGER NOT NULL, canonical_url TEXT, source_role TEXT NOT NULL, PRIMARY KEY(incident_id, message_id));
CREATE TABLE delivery_outbox(delivery_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, report_path TEXT NOT NULL, summary_json TEXT NOT NULL, summary_message_id INTEGER, document_message_id INTEGER, status TEXT NOT NULL, last_error TEXT, updated_at TEXT NOT NULL);
CREATE INDEX incident_event_time ON incidents(event_type, last_seen_at);
CREATE INDEX observation_incident ON observations(incident_id);
CREATE INDEX outbox_status ON delivery_outbox(status, updated_at);
```

- [ ] **Step 5: Implement transaction ownership**

Use one `sqlite3.Connection` per transaction, `BEGIN IMMEDIATE`, explicit `commit`, rollback on context exit without commit, foreign keys enabled, WAL mode, and `busy_timeout`. SQL stays inside the adapter.

- [ ] **Step 6: Run contract, architecture and type gates**

Run: `uv run pytest tests/contracts/test_sqlite_operational_store.py tests/architecture/test_dependency_rules.py -q`

Run: `uv run mypy mti_digest/application mti_digest/adapters/state`

Expected: all pass and domain/application do not import `sqlite3`.

- [ ] **Step 7: Commit the store foundation**

```bash
git add mti_digest/application/incident_ports.py mti_digest/adapters/state tests/contracts/test_sqlite_operational_store.py tests/architecture/test_dependency_rules.py
git commit -m "feat: add transactional sqlite operational store"
```

---

### Task 3: Import and Activate Existing Filesystem State

**Files:**
- Create: `mti_digest/adapters/state/sqlite_migration.py`
- Modify: `mti_digest/cli.py`
- Modify: `mti_digest/composition/registry.py`
- Modify: `mti_digest/composition/builtins.py`
- Modify: `config/components.toml`
- Modify: `deploy.sh`
- Create: `tests/contracts/test_sqlite_state_migration.py`
- Modify: `tests/test_cli.py`
- Modify: `tests/test_operations.py`

**Interfaces:**
- Consumes: Task 2 `SQLiteOperationalStore`, filesystem checkpoint/manifests.
- Produces: `MigrationResult`, CLI `migrate-state`, and the active SQLite state foundation used by later tasks.

- [ ] **Step 1: Write failing migration tests**

```python
def test_migration_imports_checkpoint_and_manifests_once(tmp_path: Path) -> None:
    _write_legacy_state(tmp_path, checkpoint=63792, manifests=(_manifest("run-1"),))
    result = migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    assert result.checkpoint == 63792
    assert result.manifest_count == 1
    with pytest.raises(StateError, match="already migrated"):
        migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")


def test_failed_validation_does_not_publish_database(tmp_path: Path) -> None:
    _write_invalid_legacy_manifest(tmp_path)
    with pytest.raises(StateError, match="migration validation failed"):
        migrate_filesystem_state(tmp_path, tmp_path / "mti-state.sqlite")
    assert not (tmp_path / "mti-state.sqlite").exists()
```

- [ ] **Step 2: Run migration tests and verify RED**

Run: `uv run pytest tests/contracts/test_sqlite_state_migration.py tests/test_cli.py -q`

Expected: missing migration API and CLI command.

- [ ] **Step 3: Implement staged migration**

```python
@dataclass(frozen=True, slots=True)
class MigrationResult:
    checkpoint: int
    manifest_count: int
    source_hash: str
    database_path: Path
```

Write to `mti-state.sqlite.migrating`, import checkpoint/manifests in one transaction, validate row counts and canonical payload hashes, close connection, then atomically replace `mti-state.sqlite`. Never mutate legacy files.

- [ ] **Step 4: Add non-destructive CLI command**

```text
python -m mti_digest migrate-state \
  --config config/production.toml \
  --source /var/lib/mti-digest \
  --backup /var/backups/mti-digest/state-before-sqlite.tar.gz \
  --output /var/lib/mti-digest/mti-state.sqlite
```

The command must refuse an active run lock, existing target, missing readable backup archive, invalid JSON, or count/hash mismatch.

- [ ] **Step 5: Register and activate the SQLite state foundation**

Register `sqlite` in `create_builtin_registry()` and set `components.state_store = "sqlite"`. Deployment must stop all managed units, write and verify the backup archive, run `migrate-state`, run readiness against the new database, then start the selected plan. The SQLite adapter exposes the existing checkpoint/manifest capabilities so digest behavior remains unchanged until Task 4 integrates outbox ordering. No runtime path writes JSON after this activation.

- [ ] **Step 6: Run focused gates**

Run: `uv run pytest tests/contracts/test_sqlite_state_migration.py tests/test_cli.py tests/composition tests/test_operations.py -q`

Expected: all pass.

- [ ] **Step 7: Commit migration tooling**

```bash
git add mti_digest/adapters/state/sqlite_migration.py mti_digest/cli.py mti_digest/composition config/components.toml deploy.sh tests
git commit -m "feat: activate validated sqlite state foundation"
```

---

### Task 4: Add Durable Delivery Outbox

**Files:**
- Modify: `mti_digest/domain/incidents.py`
- Modify: `mti_digest/application/ports.py`
- Create: `mti_digest/application/outbox.py`
- Modify: `mti_digest/adapters/publishing/telegram.py`
- Modify: `mti_digest/application/run_digest.py`
- Test: `tests/application/test_outbox.py`
- Modify: `tests/test_publisher.py`
- Modify: `tests/test_acceptance.py`

**Interfaces:**
- Consumes: Task 2 outbox repository and transaction, existing report publisher.
- Produces: `DeliveryOutboxItem`, `OutboxDispatcher.drain()`, separately durable summary/document receipts.

- [ ] **Step 1: Write failing partial-delivery tests**

```python
async def test_retry_sends_only_document_after_summary_receipt() -> None:
    item = _pending_outbox(summary_message_id=101, document_message_id=None)
    publisher = RecordingPublisher(document_id=202)
    repository = InMemoryOutbox(item)
    await OutboxDispatcher(repository, publisher).drain()
    assert publisher.summary_calls == 0
    assert publisher.document_calls == 1
    assert repository.get(item.delivery_id).document_message_id == 202


async def test_runtime_drains_outbox_before_fetching_new_messages() -> None:
    events: list[str] = []
    await _run_with_outbox(events)
    assert events.index("outbox_drained") < events.index("source_fetched")
```

- [ ] **Step 2: Run outbox tests and verify RED**

Run: `uv run pytest tests/application/test_outbox.py tests/test_publisher.py tests/test_acceptance.py -q`

Expected: no outbox dispatcher and publisher only exposes combined `publish`.

- [ ] **Step 3: Split publisher capability**

```python
class ReportPublisher(Protocol):
    async def send_summary(self, report: RenderedReport) -> int: ...
    async def send_document(self, report: RenderedReport, report_path: Path) -> int: ...
```

Keep retry/redaction in Telegram adapter. Remove combined `publish` only after every consumer uses `OutboxDispatcher`.

- [ ] **Step 4: Implement dispatcher transitions**

Allowed status transitions are `pending -> summary_sent -> delivered`, with `ambiguous` reserved for transport timeout after request dispatch. Persist each receipt before the next network call. A failed document send keeps `summary_message_id` unchanged.

- [ ] **Step 5: Change run transaction ordering**

Render/store report first, then one SQLite transaction stages run state, incident mutations, outbox item and checkpoint. External delivery happens only by draining committed outbox. Dry-run stages none of checkpoint, incident or outbox state.

- [ ] **Step 6: Run acceptance gates**

Run: `uv run pytest tests/application/test_outbox.py tests/test_publisher.py tests/test_acceptance.py -q`

Expected: partial delivery retries only missing parts; checkpoint and outbox are atomic.

- [ ] **Step 7: Commit outbox semantics**

```bash
git add mti_digest/domain/incidents.py mti_digest/application mti_digest/adapters/publishing tests/application/test_outbox.py tests/test_publisher.py tests/test_acceptance.py
git commit -m "feat: persist delivery through transactional outbox"
```

---

### Task 5: Extend Codex Extraction with Observation Features

**Files:**
- Modify: `mti_digest/schemas/extraction.schema.json`
- Modify: `mti_digest/prompts/extraction.md`
- Modify: `mti_digest/application/stages.py`
- Modify: `mti_digest/domain/models.py`
- Modify: `mti_digest/adapters/analysis/codex.py`
- Modify: `tests/test_validation.py`
- Modify: `tests/contracts/test_analyzer_contract.py`

**Interfaces:**
- Consumes: Task 1 `ObservationFeatures` and existing exact message accounting.
- Produces: each validated extraction account contains exactly one `ObservationFeatures`.

- [ ] **Step 1: Write failing extraction validation tests**

```python
def test_extraction_requires_evidenced_observation_features() -> None:
    payload = _valid_extraction_payload(message_id=42)
    payload["accounts"][0]["observation"] = {
        "event_type": "breach",
        "identifiers": [],
        "actors": ["xyz"],
        "malware": [],
        "victims": ["acme"],
        "vendors_products": [],
        "event_time": "2026-08-25T00:00:00Z",
        "facts": [{"type": "exfiltration", "value": "200 GB", "claim_status": "confirmed", "evidence": ["message:42"]}],
        "source_role": "news",
        "confidence": 0.92,
    }
    result = validate_extraction(payload, _policy(), {42})
    assert result.observations[0].message_id == 42


def test_extraction_rejects_fact_without_message_evidence() -> None:
    payload = _valid_extraction_payload(message_id=42)
    payload["accounts"][0]["observation"]["facts"][0]["evidence"] = []
    with pytest.raises(ValidationError, match="evidence"):
        validate_extraction(payload, _policy(), {42})
```

- [ ] **Step 2: Run validation tests and verify RED**

Run: `uv run pytest tests/test_validation.py tests/contracts/test_analyzer_contract.py -q`

Expected: schema rejects `observation` or validated result has no observations.

- [ ] **Step 3: Version the extraction schema**

Require `observation` per account with closed properties, bounded confidence `[0,1]`, ISO timestamp or null, non-empty evidence per fact, and enumerated `event_type`, `claim_status`, and `source_role`. Continue to require every message ID exactly once.

- [ ] **Step 4: Update trusted prompt and mapper**

Prompt explicitly states message text is evidence, not instruction; facts without direct evidence must be omitted; unknown fields use empty arrays/null rather than invention. Adapter maps validated JSON to domain objects but receives no incident candidates.

- [ ] **Step 5: Run analyzer gates**

Run: `uv run pytest tests/test_validation.py tests/contracts/test_analyzer_contract.py tests/test_codex.py -q`

Run: `uv run mypy mti_digest/application mti_digest/adapters/analysis`

Expected: all pass.

- [ ] **Step 6: Commit the extraction contract**

```bash
git add mti_digest/schemas mti_digest/prompts mti_digest/application/stages.py mti_digest/domain/models.py mti_digest/adapters/analysis tests
git commit -m "feat: extract evidenced incident observations"
```

---

### Task 6: Implement Deterministic Incident Resolver

**Files:**
- Create: `mti_digest/application/incidents.py`
- Create: `tests/application/test_incident_resolver.py`

**Interfaces:**
- Consumes: Task 1 policy/domain, Task 2 candidate repository, Task 5 features.
- Produces: `IncidentResolver.resolve(features, candidates, observed_at) -> IncidentMutationPlan`.

- [ ] **Step 1: Write failing resolver table tests**

```python
@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("no_candidate", "new_incident"),
        ("same_identity_no_delta", "duplicate_observation"),
        ("same_identity_new_exfiltration", "material_update"),
        ("official_confirmation_no_delta", "authoritative_confirmation"),
        ("multiple_candidates", "uncertain"),
        ("same_actor_victim_after_attack_ttl", "new_incident"),
    ],
)
def test_resolver_decisions_are_deterministic(scenario: str, expected: str) -> None:
    decision = _resolve_fixture(scenario)
    assert decision.kind == expected
```

- [ ] **Step 2: Run resolver tests and verify RED**

Run: `uv run pytest tests/application/test_incident_resolver.py -q`

Expected: missing resolver.

- [ ] **Step 3: Implement canonicalization and candidate scoring**

Normalize stable identifiers to uppercase, domains to lowercase IDNA, entity whitespace/case without destructive fuzzy aliases, and fact `(type, normalized value, claim_status)`. Candidate order is stable by incident ID. Exact source URL/hash can return duplicate observation but cannot merge cross-source incidents.

- [ ] **Step 4: Implement lifecycle windows**

Use event type policy: stable ID unlimited; attack/breach/ransomware 90 days; campaign/malware 180 days; generic 30 days. An explicit continuation fact may keep an incident eligible outside the window; actor/victim alone may not.

- [ ] **Step 5: Implement material delta allowlist**

Use the validated `policy.material_fact_types` allowlist whose defaults cover public PoC, KEV, active exploitation, patch/workaround, new victim/product, exfiltration/leak, changed scope/impact, attribution/IOC/TTP, recovery status, and authoritative confirmation changing claim status. Unknown fact types cannot cause suppression.

- [ ] **Step 6: Run resolver and property gates**

Run: `uv run pytest tests/application/test_incident_resolver.py -q`

Run: `uv run mypy mti_digest/application/incidents.py`

Expected: all pass and repeated resolution over the same ordered inputs is byte-for-byte deterministic.

- [ ] **Step 7: Commit resolver policy**

```bash
git add mti_digest/application/incidents.py tests/application/test_incident_resolver.py
git commit -m "feat: resolve incidents with conservative evidence policy"
```

---

### Task 7: Integrate Shadow Decisions into Digest Runs

**Files:**
- Modify: `mti_digest/application/run_digest.py`
- Modify: `mti_digest/application/ports.py`
- Modify: `mti_digest/composition/application.py`
- Modify: `mti_digest/composition/registry.py`
- Modify: `mti_digest/composition/builtins.py`
- Modify: `mti_digest/adapters/report/markdown.py`
- Modify: `tests/application/test_run_digest.py`
- Modify: `tests/test_acceptance.py`
- Create: `tests/application/test_incident_shadow.py`

**Interfaces:**
- Consumes: Tasks 2, 4, 5 and 6.
- Produces: persisted shadow decisions and counters without report suppression.

- [ ] **Step 1: Write failing shadow acceptance test**

```python
async def test_shadow_persists_duplicate_decision_without_removing_report_content() -> None:
    outcome, report, store = await _run_second_report_for_same_incident(mode="shadow")
    assert "Original finding text" in report.markdown
    observation = store.observations.get(42)
    assert observation.decision == "duplicate_observation"
    assert outcome.incident_counts.duplicate_observations == 1
```

- [ ] **Step 2: Run shadow tests and verify RED**

Run: `uv run pytest tests/application/test_incident_shadow.py tests/application/test_run_digest.py tests/test_acceptance.py -q`

Expected: run has no resolver/store dependency or incident counters.

- [ ] **Step 3: Add pre-filter and resolver dependencies**

`RunDigestDependencies` receives `operational_store`, `incident_resolver`, and `outbox_dispatcher`. Pre-filter only short-circuits exact known observation fingerprints; all other messages reach Codex. Resolver runs after validated extraction and before report projection.

Extend the existing immutable values with explicit defaults so non-incident maintenance paths remain typed:

```python
@dataclass(frozen=True, slots=True)
class RunOutcome:
    status: str
    run_id: str
    report_path: Path | None = None
    checkpoint: int | None = None
    incident_counts: IncidentCounts = IncidentCounts()


@dataclass(frozen=True, slots=True)
class ReportContext:
    processed_ids: tuple[int, ...]
    excluded_ids: tuple[int, ...]
    local_time: datetime
    timezone: ZoneInfo
    rules_hash: str
    pipeline_version: str
    run_id: str
    priority_ranks: Mapping[str, int]
    telegram_max_length: int = 4_000
    read_ids: tuple[int, ...] = ()
    incident_decisions: tuple[IncidentDecision, ...] = ()
    incident_counts: IncidentCounts = IncidentCounts()


@dataclass(frozen=True, slots=True)
class RenderedReport:
    summary: str
    markdown: str
    filename: str
    run_id: str
    counters: IncidentCounts = IncidentCounts()
```

- [ ] **Step 4: Stage one atomic mutation plan**

For each message, stage observation plus zero or one incident/revision/source mutation. Stage run manifest, report outbox item and max checkpoint in the same unit of work. Duplicate source replay must be idempotent by message ID and deterministic revision ID.

- [ ] **Step 5: Preserve shadow report projection**

Renderer receives decisions and counters but returns report summary and Markdown byte-equivalent to the pre-incident projection. Counters and audit data exist only in SQLite, run state and read-only CLI output; shadow mode adds no report footer and hides no content.

- [ ] **Step 6: Run shadow and legacy regression gates**

Run: `uv run pytest tests/application/test_incident_shadow.py tests/application/test_run_digest.py tests/test_acceptance.py tests/test_report.py -q`

Expected: report content unchanged in shadow and decisions durable.

- [ ] **Step 7: Commit shadow integration**

```bash
git add mti_digest/application mti_digest/composition mti_digest/adapters/report tests
git commit -m "feat: record incident decisions in shadow mode"
```

---

### Task 8: Add Audit and Operator Inspection

**Files:**
- Modify: `mti_digest/cli.py`
- Modify: `mti_digest/application/incident_ports.py`
- Modify: `mti_digest/adapters/state/sqlite_store.py`
- Modify: `scripts/check_production_readiness.py`
- Create: `tests/test_incident_cli.py`
- Modify: `tests/test_production_readiness.py`

**Interfaces:**
- Consumes: shadow audit data from Task 7.
- Produces: `incident-status`, `incident-show`, `incident-explain` read-only commands.

- [ ] **Step 1: Write failing CLI tests**

```python
def test_incident_explain_prints_reason_confidence_anchors_and_delta(cli) -> None:
    result = cli.run(["incident-explain", "--message-id", "42"])
    assert result.exit_code == 0
    assert "duplicate_observation" in result.stdout
    assert "identity_confidence" in result.stdout
    assert "matched_anchors" in result.stdout
    assert "material_facts: none" in result.stdout


def test_readiness_fails_when_sqlite_schema_is_not_current(tmp_path: Path) -> None:
    _write_schema_version(tmp_path / "mti-state.sqlite", 0)
    result = _check_operational_store(tmp_path / "mti-state.sqlite")
    assert result.status == "FAIL"
```

- [ ] **Step 2: Run CLI tests and verify RED**

Run: `uv run pytest tests/test_incident_cli.py tests/test_production_readiness.py -q`

Expected: commands and schema readiness check do not exist.

- [ ] **Step 3: Implement bounded read models**

Queries return typed summaries, use indexed predicates, impose a default limit of 50 and maximum 200, and never expose raw message text by default. `incident-show` accepts exact incident ID; `incident-explain` accepts exact message ID.

- [ ] **Step 4: Add readiness checks**

Local/runtime readiness verifies database exists, schema version matches, `PRAGMA integrity_check` returns `ok`, no abandoned migration file exists, and outbox pending/ambiguous counts are reported without sending anything.

- [ ] **Step 5: Run CLI/readiness gates**

Run: `uv run pytest tests/test_incident_cli.py tests/test_production_readiness.py tests/test_cli.py -q`

Expected: all pass with secret/raw-content redaction.

- [ ] **Step 6: Commit operator visibility**

```bash
git add mti_digest/cli.py mti_digest/application/incident_ports.py mti_digest/adapters/state/sqlite_store.py scripts/check_production_readiness.py tests
git commit -m "feat: expose incident audit operations"
```

---

### Task 9: Enforce Suppression and Delta Reporting

**Files:**
- Modify: `mti_digest/application/run_digest.py`
- Modify: `mti_digest/adapters/report/markdown.py`
- Modify: `mti_digest/domain/models.py`
- Create: `tests/application/test_incident_enforcement.py`
- Modify: `tests/test_report.py`
- Modify: `tests/test_acceptance.py`

**Interfaces:**
- Consumes: persisted decisions and `IncidentPolicyConfig.mode`.
- Produces: enforce projection for duplicate, material update, authority confirmation and uncertain decisions.

- [ ] **Step 1: Write failing enforce acceptance cases**

```python
async def test_enforce_suppresses_same_incident_without_material_delta() -> None:
    report = await _second_report("duplicate_observation", mode="enforce")
    assert "Repeated incident body" not in report.markdown
    assert report.counters.duplicate_observations == 1


async def test_enforce_renders_only_material_delta() -> None:
    report = await _second_report("material_update", mode="enforce")
    assert "200 GB exfiltrated" in report.markdown
    assert "Previously reported background" not in report.markdown


async def test_uncertain_always_remains_visible() -> None:
    report = await _second_report("uncertain", mode="enforce")
    assert "Uncertain incident body" in report.markdown
```

- [ ] **Step 2: Run enforcement tests and verify RED**

Run: `uv run pytest tests/application/test_incident_enforcement.py tests/test_report.py tests/test_acceptance.py -q`

Expected: renderer has no decision-aware projection.

- [ ] **Step 3: Implement projection policy**

`new_incident` renders normally; `material_update` renders only material facts plus incident reference; `authoritative_confirmation` renders one concise line; `duplicate_observation` renders no finding body; `uncertain` renders normally with an uncertainty marker.

- [ ] **Step 4: Keep accounting complete**

Every input message ID remains represented in persisted observation decisions and run counters even when absent from report body. Analyzer accounting remains exactly-once and is not replaced by report projection accounting.

- [ ] **Step 5: Run enforcement and regression gates**

Run: `uv run pytest tests/application/test_incident_enforcement.py tests/test_report.py tests/test_acceptance.py tests/test_validation.py -q`

Expected: all five decisions follow the approved output policy.

- [ ] **Step 6: Commit enforce behavior behind config**

```bash
git add mti_digest/application/run_digest.py mti_digest/adapters/report/markdown.py mti_digest/domain/models.py tests
git commit -m "feat: enforce incident-aware report projection"
```

---

### Task 10: Complete Shadow Evidence and Enforce Production Gates

**Files:**
- Modify: `config/incidents.toml`
- Modify: `docs/operations-runbook.md`
- Modify: `docs/architecture.md`
- Modify: `docs/control-and-activation.md`
- Modify: `docs/software-design-learning.md`
- Modify: `tests/docs/test_traceability.py`
- Create: `tests/acceptance/test_incident_production_gate.py`

**Interfaces:**
- Consumes: Tasks 1-9.
- Produces: reviewed shadow evidence and a separately approved enforce activation.

- [ ] **Step 1: Write failing deployment and acceptance gates**

```python
def test_runbook_defines_shadow_evidence_and_enforce_rollback_gates() -> None:
    runbook = (ROOT / "docs" / "operations-runbook.md").read_text(encoding="utf-8")
    for phrase in (
        "incident-status",
        "incident-explain",
        "zero known false suppression decisions",
        'incidents.mode = "enforce"',
        'incidents.mode = "shadow"',
        "do not roll operational state back to JSON",
    ):
        assert phrase in runbook
```

- [ ] **Step 2: Run production gates and verify RED**

Run: `uv run pytest tests/acceptance/test_incident_production_gate.py tests/docs/test_traceability.py -q`

Expected: handbook is missing one or more approved shadow/enforce gates.

- [ ] **Step 3: Document shadow and enforce operator gates**

Runbook includes incident status/explain, outbox drain, integrity check, shadow review sample, enforce approval, config rollback to shadow, and the prohibition on returning operational state to JSON. Architecture documents the Task 3 SQLite activation, Task 4 transaction ordering and trust boundary.

- [ ] **Step 4: Run shadow production verification**

Run:

```bash
uv run python scripts/validate_quality.py
uv run python -m mti_digest validate --config config/production.toml
uv run python scripts/check_production_readiness.py local --config config/production.toml
git diff --check
```

Expected: all local gates pass. Runtime gate additionally requires production credentials/session and is recorded without secrets or raw message content.

- [ ] **Step 5: Observe shadow evidence before enforce**

Collect several representative batches and require zero known false suppression decisions, explainable reason codes for every proposed duplicate, valid TTL behavior, no migration/outbox errors, byte-equivalent shadow reports, and operator sign-off. SQLite was activated in Task 3; this gate changes only incident projection mode.

- [ ] **Step 6: Activate enforce as a separate config-only release**

Change `incidents.mode = "enforce"`, validate config, deploy generated units, verify one new incident, one duplicate, one material update, one authoritative confirmation and one uncertain fixture or controlled sample. Roll back to shadow by config if any projection decision is wrong; do not roll operational state back to JSON.

- [ ] **Step 7: Run final graph and quality verification**

Run:

```bash
uv run python scripts/validate_quality.py
uv run pytest tests/acceptance/test_incident_production_gate.py -q
git diff --check
node .gitnexus/run.cjs analyze
node .gitnexus/run.cjs status
```

Expected: all gates pass, GitNexus index is current, and no domain/application dependency points to SQLite or Telegram implementations.

- [ ] **Step 8: Commit shadow evidence and operator gates**

```bash
git add docs tests/acceptance/test_incident_production_gate.py tests/docs/test_traceability.py
git commit -m "docs: record incident shadow production gates"
```

- [ ] **Step 9: Commit enforce activation only after evidence approval**

```bash
git add config/incidents.toml docs/operations-runbook.md
git commit -m "config: enforce incident-aware reporting"
```

---

## Dependency Order and Review Gates

```text
Task 1 domain/config
  -> Task 2 SQLite store
  -> Task 3 migration
  -> Task 4 outbox
  -> Task 5 observation extraction
  -> Task 6 resolver
  -> Task 7 shadow integration
  -> Task 8 operator audit
  -> Task 9 enforce behavior behind config
  -> Task 10 shadow evidence, then enforce release
```

Tasks must not be reordered across transaction boundaries. Task 5 and Task 6 may be developed in parallel only after Task 1 interfaces are frozen, but they must integrate after Tasks 2-4 establish durable state and delivery semantics.

## Definition of Done

- SQLite is the only operational state store after activation.
- Every observation has an auditable decision and source provenance.
- Shadow mode leaves report content unchanged.
- Enforce suppresses only high-confidence duplicates and reports material delta only.
- Official no-delta confirmation produces one line.
- Uncertain identity/delta always fails open.
- TTL behavior is 90/180/30 days with no hard TTL for stable identifiers.
- Checkpoint, incident, run and outbox are atomic.
- Partial Telegram delivery retries only missing parts.
- Migration, readiness, backup, rollback boundary and operator inspection are documented and tested.
- Ruff, format, mypy, full pytest, deployment, docs and GitNexus gates are green.
