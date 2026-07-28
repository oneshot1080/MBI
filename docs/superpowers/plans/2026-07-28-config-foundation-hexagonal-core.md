# Config Foundation and Hexagonal Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Introduce the versioned production configuration contract, application ports, shared processing use case, adapter contracts, and a single composition root without changing triggered production behavior.

**Architecture:** Add the target hexagonal boundaries behind compatibility facades. Existing Telegram, Codex, publishing, state, CLI, and deployment behavior remains externally compatible while wiring moves into `bootstrap.py`.

**Tech Stack:** Python 3.12+, TOML, JSON Schema, `jsonschema`, `pytest`, `pytest-asyncio`, GitNexus.

## Global Constraints

- `config/production.toml` is the sole deployment entry point.
- Configuration is immutable after startup; no hot reload.
- Delivery completes before checkpoint commit.
- Checkpoints are monotonic and state writes remain atomic.
- Domain and application packages must not import adapters or deployment code.
- Concrete implementations appear only in composition code.
- Every symbol edit requires GitNexus upstream impact analysis.
- Every commit requires `detect_changes(scope: "staged")`.
- Preserve existing CLI commands and exit-code categories.
- Documentation, schema, tests, and contract changes ship together.

---

### Task 1: Establish a Green Characterization Baseline

**Files:**
- Modify: `tests/test_operations.py`
- Modify: `tests/test_repository_scope.py`
- Create: `tests/test_architecture_baseline.py`
- Create: `docs/architecture/system-overview.md`

**Interfaces:**
- Consumes: Current CLI, pipeline, deploy script, and repository layout.
- Produces: A green regression baseline and the initial 15-minute reading path.

- [ ] **Step 1: Run the existing suite in a writable external temp directory**

Run:

```powershell
$testTemp = New-Item -ItemType Directory -Force 'D:\SNI_BACKUP\.test-tmp\baseline'
$env:TEMP = $testTemp.FullName
$env:TMP = $testTemp.FullName
uv run --no-cache pytest -q -p no:cacheprovider
```

Expected: reproduce the known deploy-script expectation drift and workspace-sensitive repository check before changing tests.

- [ ] **Step 2: Update the deploy contract test to match the approved two-argument sample command**

```python
def test_deploy_exposes_read_only_recent_sample_as_the_service_user() -> None:
    text = _text("deploy.sh")
    assert 'sample) sample "${2:-70}" "${3:-}" ;;' in text
```

- [ ] **Step 3: Make repository-scope tests inspect tracked files, not administrator-local untracked secrets**

```python
def test_repository_contains_only_new_runtime():
    tracked_paths = set(
        subprocess.check_output(
            ["git", "ls-files"], text=True, cwd=repository_root
        ).splitlines()
    )
    assert not _tracked_sensitive_paths(tracked_paths)
    assert not set(forbidden).intersection(tracked_paths)
```

- [ ] **Step 4: Add an architecture characterization test**

```python
def test_existing_application_packages_do_not_import_future_adapter_namespace() -> None:
    for path in (ROOT / "mti_digest").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "mti_digest.adapters" not in text
```

- [ ] **Step 5: Write the initial system overview**

Document the current batch flow, checkpoint invariant, configuration entry point, current high-level files, and the target dependency direction. Explicitly label future package names as migration targets.

- [ ] **Step 6: Verify and commit**

Run:

```powershell
uv run --no-cache pytest -q -p no:cacheprovider
```

Expected: all repository tests pass except intentional platform skips.

Commit:

```bash
git add tests/test_operations.py tests/test_repository_scope.py tests/test_architecture_baseline.py docs/architecture/system-overview.md
git commit -m "test: establish refactor characterization baseline"
```

---

### Task 2: Add Immutable Configuration Models

**Files:**
- Create: `mti_digest/configuration/__init__.py`
- Create: `mti_digest/configuration/models.py`
- Create: `tests/configuration/test_models.py`

**Interfaces:**
- Consumes: Existing scalar values in `AppConfig`.
- Produces: `ApplicationSettings`, `ServiceSettings`, `TriggeredSettings`, `RealtimeSettings`, and `ComponentSettings`.

- [ ] **Step 1: Write failing immutability and discriminated-mode tests**

```python
def test_application_settings_are_immutable() -> None:
    settings = valid_settings()
    with pytest.raises(FrozenInstanceError):
        settings.service.mode = "triggered"


def test_realtime_settings_are_present_only_for_realtime_mode() -> None:
    settings = valid_settings(mode="realtime")
    assert settings.service.realtime.micro_batch_interval_minutes == 10
```

- [ ] **Step 2: Run the focused test**

Run:

```bash
uv run pytest tests/configuration/test_models.py -q
```

Expected: FAIL because `mti_digest.configuration.models` does not exist.

- [ ] **Step 3: Implement the immutable settings types**

```python
RuntimeMode = Literal["triggered", "realtime"]
DispatchPolicyName = Literal["immediate", "micro_batch"]
ScheduleType = Literal["structured", "raw_calendar"]


@dataclass(frozen=True, slots=True)
class RealtimeSettings:
    active_start: time
    active_end: time
    overnight_report_at: time
    morning_report_at: time
    dispatch_policy: DispatchPolicyName
    micro_batch_interval_minutes: int


@dataclass(frozen=True, slots=True)
class ServiceSettings:
    mode: RuntimeMode
    timezone: ZoneInfo
    active_days: tuple[int, ...]
    trigger: TriggeredSettings
    realtime: RealtimeSettings


@dataclass(frozen=True, slots=True)
class ApplicationSettings:
    config_version: int
    service: ServiceSettings
    components: ComponentSettings
    analysis: AnalysisSettings
    delivery: DeliverySettings
    rules: tuple[RuleDefinition, ...]
    bundle_hash: str
```

- [ ] **Step 4: Verify and commit**

```bash
uv run pytest tests/configuration/test_models.py -q
git add mti_digest/configuration tests/configuration/test_models.py
git commit -m "feat: add immutable production settings"
```

---

### Task 3: Add Versioned Bundle Loading and Fail-Closed Validation

**Files:**
- Create: `config/production.toml`
- Create: `config/schema.json`
- Move: `config/mti_digest_rules.toml` to `config/rules/mti.toml`
- Create: `mti_digest/configuration/loader.py`
- Create: `mti_digest/configuration/validation.py`
- Modify: `mti_digest/config.py`
- Create: `tests/configuration/test_loader.py`
- Create: `tests/configuration/test_validation.py`

**Interfaces:**
- Consumes: `ApplicationSettings` from Task 2 and environment mappings.
- Produces: `load_settings(path: Path, environ: Mapping[str, str]) -> ApplicationSettings`.

- [ ] **Step 1: Write failing bundle-resolution tests**

```python
def test_load_settings_resolves_rule_include_and_hashes_complete_bundle(
    tmp_path: Path,
) -> None:
    root = write_production_bundle(tmp_path)
    settings = load_settings(root, valid_environment())
    assert settings.config_version == 1
    assert settings.rules
    assert len(settings.bundle_hash) == 64


def test_unknown_field_reports_exact_path(tmp_path: Path) -> None:
    root = write_production_bundle(tmp_path, extra_service="unknown = true")
    with pytest.raises(SchemaValidationError) as error:
        load_settings(root, valid_environment())
    assert "service.unknown" in str(error.value)
```

- [ ] **Step 2: Implement include and environment resolution**

```python
def load_settings(
    path: Path,
    environ: Mapping[str, str],
) -> ApplicationSettings:
    document = _load_toml(path)
    resolved = _resolve_includes(path.parent, document)
    resolved = _resolve_environment(resolved, environ)
    validate_schema(resolved, _schema_path(path))
    validate_semantics(resolved)
    return map_settings(resolved, bundle_hash=_hash_bundle(resolved))
```

Require include paths to remain under the root config directory and reject cycles or duplicate include paths.

- [ ] **Step 3: Add semantic validation tests**

```python
@pytest.mark.parametrize(
    ("mutator", "field"),
    [
        (lambda data: data["service"].update(active_days=[]), "service.active_days"),
        (
            lambda data: data["service"]["trigger"].update(
                schedule_type="structured", raw_calendar="*:0/10"
            ),
            "service.trigger.raw_calendar",
        ),
        (
            lambda data: data["service"]["realtime"].update(
                active_start="19:00", active_end="08:00"
            ),
            "service.realtime.active_end",
        ),
    ],
)
def test_semantic_validation_rejects_invalid_runtime_contract(
    mutator, field, valid_document
) -> None:
    mutator(valid_document)
    with pytest.raises(SemanticValidationError) as error:
        validate_semantics(valid_document)
    assert field in str(error.value)
```

- [ ] **Step 4: Preserve `load_config` as a compatibility facade**

```python
def load_config(path: Path, environ: Mapping[str, str]) -> AppConfig:
    settings = load_settings(path, environ)
    return legacy_app_config(settings)
```

Keep the existing `AppConfig` output until all callers migrate.

- [ ] **Step 5: Verify configuration and regression tests**

```bash
uv run pytest tests/configuration tests/test_config.py tests/test_cli.py -q
uv run python -m mti_digest validate --config config/production.toml
```

- [ ] **Step 6: Commit**

```bash
git add config mti_digest/configuration mti_digest/config.py tests/configuration tests/test_config.py tests/test_cli.py
git commit -m "feat: add versioned production config bundle"
```

---

### Task 4: Define Domain Models and Application Ports

**Files:**
- Create: `mti_digest/domain/__init__.py`
- Create: `mti_digest/domain/models.py`
- Create: `mti_digest/domain/policies.py`
- Create: `mti_digest/application/__init__.py`
- Create: `mti_digest/application/ports.py`
- Create: `tests/application/test_port_contracts.py`
- Modify: `mti_digest/models.py`

**Interfaces:**
- Consumes: Existing message, analysis, report, receipt, and checkpoint concepts.
- Produces: Stable domain types and runtime-checkable port contracts.

- [ ] **Step 1: Write compile-time shape and runtime protocol tests**

```python
def test_batch_source_satisfies_message_source_without_realtime_listener() -> None:
    assert isinstance(FakeBatchSource(), MessageSource)
    assert not isinstance(FakeBatchSource(), RealtimeMessageSource)


def test_realtime_source_satisfies_both_source_capabilities() -> None:
    source = FakeRealtimeSource()
    assert isinstance(source, MessageSource)
    assert isinstance(source, RealtimeMessageSource)
```

- [ ] **Step 2: Define capability-focused ports**

```python
@runtime_checkable
class MessageSource(Protocol):
    async def fetch_after(self, checkpoint: Checkpoint) -> Sequence[Message]: ...


@runtime_checkable
class RealtimeMessageSource(MessageSource, Protocol):
    def listen(self) -> AsyncIterator[Message]: ...


class Analyzer(Protocol):
    async def analyze(
        self,
        messages: Sequence[Message],
        policy: AnalysisPolicy,
    ) -> AnalysisResult: ...


class ReportPublisher(Protocol):
    async def publish(self, report: Report) -> DeliveryReceipt: ...


class CheckpointStore(Protocol):
    def load_required(self) -> Checkpoint: ...
    def commit(self, checkpoint: Checkpoint) -> Checkpoint: ...
```

- [ ] **Step 3: Re-export legacy model names**

Keep imports such as `from mti_digest.models import MessageRecord` working by re-exporting or aliasing migrated domain types during the compatibility period.

- [ ] **Step 4: Verify and commit**

```bash
uv run pytest tests/application/test_port_contracts.py tests/test_validation.py -q
git add mti_digest/domain mti_digest/application mti_digest/models.py tests/application
git commit -m "refactor: define domain and application ports"
```

---

### Task 5: Extract `ProcessMessagesUseCase`

**Files:**
- Create: `mti_digest/application/process_messages.py`
- Create: `tests/application/test_process_messages.py`
- Modify: `mti_digest/pipeline.py`
- Modify: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `Analyzer`, `ReportPublisher`, `CheckpointStore`, report renderer, rules, and messages.
- Produces: `ProcessMessagesUseCase.execute(messages: Sequence[Message]) -> RunOutcome`.

- [ ] **Step 1: Write failure-ordering tests**

```python
@pytest.mark.asyncio
async def test_checkpoint_commits_only_after_publish() -> None:
    events: list[str] = []
    use_case = build_use_case(events=events)
    await use_case.execute([message(11)])
    assert events == ["analyze", "render", "publish", "commit"]


@pytest.mark.asyncio
async def test_publish_failure_never_commits() -> None:
    store = FakeCheckpointStore()
    use_case = build_use_case(
        publisher=FailingPublisher(),
        checkpoint_store=store,
    )
    with pytest.raises(DeliveryIncompleteError):
        await use_case.execute([message(11)])
    assert store.commits == []
```

- [ ] **Step 2: Implement the use case**

```python
@dataclass(slots=True)
class ProcessMessagesUseCase:
    analyzer: Analyzer
    publisher: ReportPublisher
    checkpoint_store: CheckpointStore
    report_renderer: ReportRenderer
    analysis_policy: AnalysisPolicy

    async def execute(self, messages: Sequence[Message]) -> RunOutcome:
        ordered = tuple(sorted(messages, key=lambda item: item.id))
        analysis = await self.analyzer.analyze(ordered, self.analysis_policy)
        report = self.report_renderer.render(analysis, ordered)
        receipt = await self.publisher.publish(report)
        checkpoint = self.checkpoint_store.commit(
            Checkpoint(last_processed_message_id=ordered[-1].id)
        )
        return RunOutcome.delivered(report, receipt, checkpoint)
```

Preserve existing manifest transitions and report artifact creation by injecting focused collaborators rather than deleting them.

- [ ] **Step 3: Turn `DigestPipeline` into a compatibility orchestrator**

`DigestPipeline.run()` continues to acquire the lock and fetch messages, then delegates processing to `ProcessMessagesUseCase`.

- [ ] **Step 4: Run ordering and pipeline regressions**

```bash
uv run pytest tests/application/test_process_messages.py tests/test_pipeline.py tests/test_acceptance.py -q
```

- [ ] **Step 5: Commit**

```bash
git add mti_digest/application/process_messages.py mti_digest/pipeline.py tests/application/test_process_messages.py tests/test_pipeline.py
git commit -m "refactor: extract shared message processing use case"
```

---

### Task 6: Adapt Existing Infrastructure and Add Shared Contract Tests

**Files:**
- Create: `mti_digest/adapters/source/telegram.py`
- Create: `mti_digest/adapters/analyzer/codex.py`
- Create: `mti_digest/adapters/publisher/telegram.py`
- Create: `mti_digest/adapters/state/filesystem.py`
- Create: `tests/contracts/source_contract.py`
- Create: `tests/contracts/publisher_contract.py`
- Create: `tests/contracts/state_contract.py`
- Modify: `mti_digest/source.py`
- Modify: `mti_digest/codex.py`
- Modify: `mti_digest/publisher.py`
- Modify: `mti_digest/state.py`

**Interfaces:**
- Consumes: Ports from Task 4 and current implementations.
- Produces: Port-conforming adapters while preserving legacy imports.

- [ ] **Step 1: Write reusable contract assertions**

```python
async def assert_source_replays_after_checkpoint(
    source: MessageSource,
) -> None:
    records = await source.fetch_after(Checkpoint(10))
    assert [record.id for record in records] == [11, 12]


async def assert_publish_failure_has_no_success_receipt(
    publisher: ReportPublisher,
) -> None:
    with pytest.raises(PublisherUnavailableError):
        await publisher.publish(sample_report())
```

- [ ] **Step 2: Wrap existing implementations**

Each adapter translates configuration and provider exceptions but delegates proven transport logic to the current class during migration.

```python
class TelegramMessageSource:
    def __init__(self, client: TelegramClientAdapter) -> None:
        self._client = client

    async def fetch_after(self, checkpoint: Checkpoint) -> Sequence[Message]:
        try:
            return await self._client.fetch_after(
                checkpoint.last_processed_message_id
            )
        except SourceError as error:
            raise SourceUnavailableError("telegram source unavailable") from error
```

- [ ] **Step 3: Preserve legacy module exports**

Re-export adapter-backed compatibility classes from the existing top-level modules until cleanup.

- [ ] **Step 4: Verify contracts and existing tests**

```bash
uv run pytest tests/contracts tests/test_source.py tests/test_codex.py tests/test_publisher.py tests/test_state.py -q
```

- [ ] **Step 5: Commit**

```bash
git add mti_digest/adapters mti_digest/source.py mti_digest/codex.py mti_digest/publisher.py mti_digest/state.py tests/contracts
git commit -m "refactor: move infrastructure behind application ports"
```

---

### Task 7: Add Static Registry, Factories, and Composition Root

**Files:**
- Create: `mti_digest/composition/__init__.py`
- Create: `mti_digest/composition/registry.py`
- Create: `mti_digest/composition/factory.py`
- Create: `mti_digest/bootstrap.py`
- Create: `tests/composition/test_registry.py`
- Create: `tests/composition/test_bootstrap.py`

**Interfaces:**
- Consumes: `ApplicationSettings`, adapter builders, ports, and `ProcessMessagesUseCase`.
- Produces: `build_application(config_path: Path, environ: Mapping[str, str]) -> Application`.

- [ ] **Step 1: Write unknown-component and duplicate-registration tests**

```python
def test_registry_rejects_duplicate_identifier() -> None:
    registry = ComponentRegistry()
    registry.sources.register("telegram", first_builder)
    with pytest.raises(DuplicateComponentError):
        registry.sources.register("telegram", second_builder)


def test_factory_reports_unknown_component_path(valid_settings) -> None:
    settings = replace(
        valid_settings,
        components=replace(valid_settings.components, source="missing"),
    )
    with pytest.raises(ComponentResolutionError) as error:
        ApplicationFactory(create_builtin_registry()).create(settings)
    assert "components.source" in str(error.value)
```

- [ ] **Step 2: Implement typed registries without global state**

```python
T = TypeVar("T")


class BuilderRegistry(Generic[T]):
    def __init__(self) -> None:
        self._builders: dict[str, Callable[..., T]] = {}

    def register(self, name: str, builder: Callable[..., T]) -> None:
        if name in self._builders:
            raise DuplicateComponentError(name)
        self._builders[name] = builder

    def resolve(self, name: str) -> Callable[..., T]:
        try:
            return self._builders[name]
        except KeyError as error:
            raise ComponentResolutionError(name) from error
```

- [ ] **Step 3: Implement the single composition root**

```python
@dataclass(frozen=True, slots=True)
class ApplicationComponents:
    source: MessageSource
    analyzer: Analyzer
    publisher: ReportPublisher
    checkpoint_store: CheckpointStore
    processor: ProcessMessagesUseCase


@dataclass(slots=True)
class Application:
    settings: ApplicationSettings
    components: ApplicationComponents
    runtime: RuntimeStrategy

    async def run(self) -> None:
        await self.runtime.run()


class RuntimeFactory:
    def __init__(self, registry: ComponentRegistry) -> None:
        self._registry = registry

    def create(
        self,
        settings: ApplicationSettings,
        components: ApplicationComponents,
    ) -> RuntimeStrategy:
        builder = self._registry.runtimes.resolve(settings.service.mode)
        return builder(settings, components)


def build_application(
    config_path: Path,
    environ: Mapping[str, str],
) -> Application:
    settings = load_settings(config_path, environ)
    registry = create_builtin_registry()
    components = ApplicationFactory(registry).create(settings)
    runtime = RuntimeFactory(registry).create(settings, components)
    return Application(settings, components, runtime)
```

- [ ] **Step 4: Verify no adapter import enters domain or application**

```python
def test_dependency_direction() -> None:
    forbidden = ("mti_digest.adapters", "mti_digest.deployment")
    for package in ("domain", "application"):
        for path in (ROOT / "mti_digest" / package).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert not any(name in text for name in forbidden)
```

- [ ] **Step 5: Commit**

```bash
uv run pytest tests/composition tests/test_architecture_baseline.py -q
git add mti_digest/composition mti_digest/bootstrap.py tests/composition tests/test_architecture_baseline.py
git commit -m "feat: add explicit application composition root"
```

---

### Task 8: Rewire CLI Through the Application Facade

**Files:**
- Create: `mti_digest/entrypoints/__init__.py`
- Create: `mti_digest/entrypoints/cli.py`
- Modify: `mti_digest/cli.py`
- Modify: `mti_digest/__main__.py`
- Modify: `tests/test_cli.py`
- Modify: `README.md`

**Interfaces:**
- Consumes: `build_application` from Task 7.
- Produces: Existing CLI commands with stable exit codes and no concrete adapter construction.

- [ ] **Step 1: Add a production-wiring test**

```python
def test_cli_uses_bootstrap_instead_of_concrete_adapters(monkeypatch) -> None:
    application = Mock()
    builder = Mock(return_value=application)
    monkeypatch.setattr(entrypoint, "build_application", builder)
    assert entrypoint.main(["status"]) == 0
    builder.assert_called_once()
```

- [ ] **Step 2: Move command dispatch to the entrypoint**

Keep `mti_digest.cli.main` as a deprecated re-export:

```python
from mti_digest.entrypoints.cli import main

__all__ = ["main"]
```

The entrypoint exposes `create_parser() -> argparse.ArgumentParser`, parses arguments, builds the application, dispatches one command, and maps typed errors to the existing exit categories. `main()` must call `create_parser()` so documentation tests can inspect the real command surface.

- [ ] **Step 3: Remove production adapter construction from CLI**

Verify that `mti_digest/entrypoints/cli.py` contains no imports of concrete Telegram, Codex, or filesystem classes.

- [ ] **Step 4: Run full verification**

```bash
uv run pytest -q -p no:cacheprovider
uv run python -m mti_digest --help
uv run python -m mti_digest validate --config config/production.toml
```

- [ ] **Step 5: Update the root reading path and commit**

```bash
git add mti_digest/entrypoints mti_digest/cli.py mti_digest/__main__.py tests/test_cli.py README.md
git commit -m "refactor: route CLI through application bootstrap"
```

---

## Plan Completion Gate

Before starting the runtime/deployment plan:

```bash
uv run pytest -q -p no:cacheprovider
uv run python -m mti_digest validate --config config/production.toml
node .gitnexus/run.cjs analyze
```

Then run GitNexus `detect_changes({scope: "compare", base_ref: "<phase-start-commit>"})`. Expected result: configuration, application, composition, and adapter areas only; no unplanned runtime or deployment behavior change.
