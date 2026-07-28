# Runtime Strategies and systemd Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement config-selected triggered and realtime strategies, deterministic dispatch policies, and a fail-closed systemd deployment compiler.

**Architecture:** `RuntimeStrategy` invokes the shared `ProcessMessagesUseCase`; systemd executes a deployment plan compiled from validated settings. Realtime uses startup catch-up, immediate or micro-batch dispatch, and graceful 19:00 flush.

**Tech Stack:** Python 3.12+, asyncio, systemd unit files, pytest fake clocks, golden-file tests.

## Global Constraints

- Requires completion of `2026-07-28-config-foundation-hexagonal-core.md`.
- `ProcessMessagesUseCase` remains the only message-processing lifecycle.
- Realtime listener never opens before startup catch-up commits.
- Off-hours messages remain recoverable from the durable checkpoint.
- Invalid generated units cannot replace active units.
- Runtime schedules use `Asia/Ho_Chi_Minh` unless config specifies another valid zone.
- Initial production `active_days` are Monday through Friday.
- Every symbol edit requires impact analysis; every commit requires staged change detection.

---

### Task 1: Define Runtime and Deployment Contracts

**Files:**
- Create: `mti_digest/runtime/contracts.py`
- Create: `mti_digest/deployment/models.py`
- Create: `tests/runtime/test_contracts.py`

**Interfaces:**
- Consumes: `ApplicationSettings`, `ProcessMessagesUseCase`, and application ports.
- Produces: `RuntimeStrategy.run()`, `DispatchPolicy.accept()/flush()`, and immutable `DeploymentPlan`.

- [ ] **Step 1: Write contract tests**

```python
def test_deployment_plan_is_immutable() -> None:
    plan = DeploymentPlan(units=(unit("digest.service"),))
    with pytest.raises(FrozenInstanceError):
        plan.units = ()


@pytest.mark.asyncio
async def test_dispatch_policy_flush_returns_messages_in_source_order() -> None:
    policy = MicroBatchDispatchPolicy(interval=timedelta(minutes=10))
    await policy.accept(message(12))
    await policy.accept(message(11))
    assert [item.id for item in await policy.flush()] == [11, 12]
```

- [ ] **Step 2: Implement exact contracts**

```python
class RuntimeStrategy(Protocol):
    async def run(self) -> None: ...


class DispatchPolicy(Protocol):
    async def accept(self, message: Message) -> tuple[Message, ...]: ...
    async def flush(self) -> tuple[Message, ...]: ...


@dataclass(frozen=True, slots=True)
class SystemdUnit:
    name: str
    content: str


@dataclass(frozen=True, slots=True)
class DeploymentPlan:
    units: tuple[SystemdUnit, ...]
    enable: tuple[str, ...]
    start: tuple[str, ...]
```

- [ ] **Step 3: Verify and commit**

```bash
uv run pytest tests/runtime/test_contracts.py -q
git add mti_digest/runtime/contracts.py mti_digest/deployment/models.py tests/runtime/test_contracts.py
git commit -m "feat: define runtime and deployment contracts"
```

---

### Task 2: Implement Triggered Runtime

**Files:**
- Create: `mti_digest/runtime/triggered.py`
- Create: `tests/runtime/test_triggered.py`
- Modify: `mti_digest/composition/registry.py`
- Modify: `mti_digest/composition/factory.py`

**Interfaces:**
- Consumes: `MessageSource`, `CheckpointStore`, `ProcessMessagesUseCase`.
- Produces: `TriggeredRuntime.run() -> None`.

- [ ] **Step 1: Write no-message and processing tests**

```python
@pytest.mark.asyncio
async def test_triggered_runtime_fetches_after_checkpoint_once() -> None:
    runtime, source, processor = build_triggered_runtime()
    await runtime.run()
    source.fetch_after.assert_awaited_once_with(Checkpoint(10))
    processor.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_triggered_runtime_is_silent_when_no_messages() -> None:
    runtime, _, processor = build_triggered_runtime(messages=())
    await runtime.run()
    processor.execute.assert_not_awaited()
```

- [ ] **Step 2: Implement the strategy**

```python
@dataclass(slots=True)
class TriggeredRuntime:
    source: MessageSource
    checkpoint_store: CheckpointStore
    processor: ProcessMessagesUseCase

    async def run(self) -> None:
        checkpoint = self.checkpoint_store.load_required()
        messages = await self.source.fetch_after(checkpoint)
        if messages:
            await self.processor.execute(messages)
```

- [ ] **Step 3: Register and verify**

```bash
uv run pytest tests/runtime/test_triggered.py tests/test_pipeline.py tests/test_acceptance.py -q
git add mti_digest/runtime/triggered.py mti_digest/composition tests/runtime/test_triggered.py
git commit -m "feat: add config-selected triggered runtime"
```

---

### Task 3: Compile Triggered systemd Units

**Files:**
- Create: `mti_digest/deployment/systemd_compiler.py`
- Create: `tests/deployment/golden/triggered.service`
- Create: `tests/deployment/golden/triggered.timer`
- Create: `tests/deployment/test_systemd_compiler.py`

**Interfaces:**
- Consumes: Validated `ApplicationSettings`.
- Produces: `SystemdCompiler.compile(settings) -> DeploymentPlan`.

- [ ] **Step 1: Write golden-file tests**

```python
def test_structured_trigger_schedule_matches_golden(valid_triggered_settings) -> None:
    plan = SystemdCompiler().compile(valid_triggered_settings)
    assert unit(plan, "mti-digest.service") == golden("triggered.service")
    assert unit(plan, "mti-digest.timer") == golden("triggered.timer")


def test_raw_calendar_is_emitted_verbatim_only_after_validation(settings) -> None:
    settings = with_raw_calendar(settings, "Mon..Fri *-*-* 07..18:00:00")
    plan = SystemdCompiler().compile(settings)
    assert "OnCalendar=Mon..Fri *-*-* 07..18:00:00" in unit(
        plan, "mti-digest.timer"
    )
```

- [ ] **Step 2: Implement deterministic rendering**

Render units from constant templates with escaped values. Do not read environment variables or the filesystem inside the compiler.

```python
class SystemdCompiler:
    def compile(self, settings: ApplicationSettings) -> DeploymentPlan:
        if settings.service.mode == "triggered":
            return self._triggered(settings)
        return self._realtime(settings)
```

- [ ] **Step 3: Verify generated units**

On Linux:

```bash
systemd-analyze verify tests/deployment/golden/triggered.service tests/deployment/golden/triggered.timer
```

On Windows, golden tests must pass and Linux verification remains a production-readiness gate.

- [ ] **Step 4: Commit**

```bash
uv run pytest tests/deployment/test_systemd_compiler.py -q
git add mti_digest/deployment tests/deployment
git commit -m "feat: compile triggered systemd deployment"
```

---

### Task 4: Implement Immediate and Micro-Batch Dispatch

**Files:**
- Create: `mti_digest/runtime/dispatch.py`
- Create: `tests/runtime/test_dispatch.py`

**Interfaces:**
- Consumes: Messages, clock, and configured interval.
- Produces: `ImmediateDispatchPolicy` and `MicroBatchDispatchPolicy`.

- [ ] **Step 1: Write deterministic dispatch tests**

```python
@pytest.mark.asyncio
async def test_immediate_policy_releases_each_message() -> None:
    policy = ImmediateDispatchPolicy()
    assert await policy.accept(message(11)) == (message(11),)


@pytest.mark.asyncio
async def test_micro_batch_releases_buffer_at_deadline(fake_clock) -> None:
    policy = MicroBatchDispatchPolicy(
        interval=timedelta(minutes=10),
        clock=fake_clock,
    )
    assert await policy.accept(message(11)) == ()
    fake_clock.advance(minutes=10)
    assert await policy.due() == (message(11),)
```

- [ ] **Step 2: Implement policies without durable state**

Keep messages ordered by ID and deduplicate repeated IDs. `flush()` empties the buffer only after returning an immutable tuple to the caller.

- [ ] **Step 3: Verify and commit**

```bash
uv run pytest tests/runtime/test_dispatch.py -q
git add mti_digest/runtime/dispatch.py tests/runtime/test_dispatch.py
git commit -m "feat: add realtime dispatch policies"
```

---

### Task 5: Implement the Realtime State Machine

**Files:**
- Create: `mti_digest/runtime/realtime.py`
- Create: `mti_digest/runtime/state_machine.py`
- Create: `tests/runtime/test_realtime.py`
- Create: `tests/runtime/test_state_machine.py`

**Interfaces:**
- Consumes: `RealtimeMessageSource`, `CheckpointStore`, `ProcessMessagesUseCase`, `DispatchPolicy`, clock, and shutdown signal.
- Produces: `RealtimeRuntime.run()`, `run_overnight_batch()`, `start()`, `receive()`, `flush()`, and `shutdown()`.

- [ ] **Step 1: Test catch-up-before-listen ordering**

```python
@pytest.mark.asyncio
async def test_startup_catch_up_commits_before_listener_opens() -> None:
    events: list[str] = []
    runtime = build_realtime_runtime(events=events)
    await runtime.start()
    assert events[:3] == ["fetch_after", "process", "listen"]
```

- [ ] **Step 2: Test restart replay**

```python
@pytest.mark.asyncio
async def test_restart_replays_uncommitted_buffer() -> None:
    first = build_realtime_runtime(publisher=FailingPublisher())
    await first.receive(message(11))
    with pytest.raises(DeliveryIncompleteError):
        await first.flush()
    assert first.store.load_required() == Checkpoint(10)

    second = build_realtime_runtime(store=first.store, source_ids=(11,))
    await second.start()
    assert second.processor.processed_ids == [11]
```

- [ ] **Step 3: Test shutdown flush**

```python
@pytest.mark.asyncio
async def test_1900_shutdown_flushes_then_closes_listener() -> None:
    events: list[str] = []
    runtime = build_realtime_runtime(events=events, buffered=(message(11),))
    await runtime.shutdown()
    assert events == ["process", "commit", "close_listener"]
```

- [ ] **Step 4: Implement explicit states**

```python
class RuntimeState(Enum):
    OFF_HOURS = auto()
    STARTUP_CATCH_UP = auto()
    MONITORING = auto()
    BUFFERING = auto()
    FLUSHING = auto()
    SHUTTING_DOWN = auto()
    STOPPED = auto()
```

Reject invalid transitions with `InvalidTransitionError`. Do not encode time-of-day scheduling in the state machine; systemd owns start/stop times.

Implement the operation methods with these responsibilities:

```python
async def run_overnight_batch(self) -> None:
    checkpoint = self.checkpoint_store.load_required()
    messages = await self.source.fetch_after(checkpoint)
    if messages:
        await self.processor.execute(messages)


async def start(self) -> None:
    self.state_machine.transition(RuntimeState.STARTUP_CATCH_UP)
    await self.run_overnight_batch()
    self.state_machine.transition(RuntimeState.MONITORING)
    self._listener = self.source.listen()


async def receive(self, message: Message) -> None:
    released = await self.dispatch_policy.accept(message)
    if released:
        await self.processor.execute(released)


async def flush(self) -> None:
    messages = await self.dispatch_policy.flush()
    if messages:
        await self.processor.execute(messages)
```

- [ ] **Step 5: Verify and commit**

```bash
uv run pytest tests/runtime/test_realtime.py tests/runtime/test_state_machine.py -q
git add mti_digest/runtime/realtime.py mti_digest/runtime/state_machine.py tests/runtime
git commit -m "feat: add recoverable realtime runtime"
```

---

### Task 6: Compile the Realtime Deployment Plan

**Files:**
- Modify: `mti_digest/deployment/systemd_compiler.py`
- Create: `tests/deployment/golden/realtime.service`
- Create: `tests/deployment/golden/overnight.service`
- Create: `tests/deployment/golden/overnight.timer`
- Create: `tests/deployment/golden/realtime-start.timer`
- Create: `tests/deployment/golden/realtime-stop.timer`
- Modify: `tests/deployment/test_systemd_compiler.py`

**Interfaces:**
- Consumes: Realtime service settings and active days.
- Produces: 07:00 catch-up, 08:00 start, and 19:00 stop units.

- [ ] **Step 1: Add exact calendar tests**

```python
def test_realtime_plan_contains_approved_daily_transitions(settings) -> None:
    plan = SystemdCompiler().compile(settings)
    assert "07:00:00" in unit(plan, "mti-digest-overnight.timer")
    assert "08:00:00" in unit(plan, "mti-digest-realtime-start.timer")
    assert "19:00:00" in unit(plan, "mti-digest-realtime-stop.timer")
    assert "Mon..Fri" in unit(plan, "mti-digest-overnight.timer")
```

- [ ] **Step 2: Enforce catch-up before listener activation**

The realtime service command performs startup catch-up itself. Its unit starts only at 08:00 and uses `Restart=on-failure` with bounded restart delay. Every restart repeats catch-up from the committed checkpoint.

- [ ] **Step 3: Verify and commit**

```bash
uv run pytest tests/deployment tests/runtime -q
git add mti_digest/deployment/systemd_compiler.py tests/deployment
git commit -m "feat: compile realtime systemd lifecycle"
```

---

### Task 7: Make Deployment Activation Fail Closed

**Files:**
- Modify: `deploy.sh`
- Modify: `scripts/check_production_readiness.py`
- Modify: `tests/test_operations.py`
- Modify: `tests/test_production_readiness.py`
- Modify: `docs/RUNBOOK.md`

**Interfaces:**
- Consumes: `DeploymentPlan` output and staged runtime.
- Produces: Validated atomic activation and previous-runtime rollback.

- [ ] **Step 1: Write shell contract tests**

Assert this order in `deploy.sh`:

```text
stage runtime
validate config
compile units
systemd-analyze verify staged units
stop active schedule
activate runtime and units
start new schedule
```

- [ ] **Step 2: Add a compiler CLI command**

Expose:

```bash
python -m mti_digest compile-deployment \
  --config config/production.toml \
  --output /var/lib/mti-digest/units.next
```

The command writes only validated units beneath the explicit output directory.

- [ ] **Step 3: Stage and verify before stopping production**

Update `deploy.sh sync` so every staging failure exits before `systemctl stop`. Preserve `runtime.previous` and the previous unit directory until new units start successfully.

- [ ] **Step 4: Run operational verification**

```bash
uv run pytest tests/test_operations.py tests/test_production_readiness.py tests/deployment -q
shellcheck deploy.sh
```

- [ ] **Step 5: Commit**

```bash
git add deploy.sh scripts/check_production_readiness.py tests/test_operations.py tests/test_production_readiness.py docs/RUNBOOK.md
git commit -m "feat: activate compiled runtime plans fail closed"
```

---

### Task 8: Add End-to-End Runtime Acceptance Tests

**Files:**
- Create: `tests/test_runtime_acceptance.py`
- Modify: `tests/test_acceptance.py`

**Interfaces:**
- Consumes: Complete composition root, fake source, fake clock, fake publisher, and filesystem state.
- Produces: Executable proof of the approved schedule and recovery contract.

- [ ] **Step 1: Test Monday backlog**

```python
@pytest.mark.asyncio
async def test_monday_0700_reports_weekend_backlog() -> None:
    app = build_test_application(
        now="2026-08-03T07:00:00+07:00",
        checkpoint=100,
        source_ids=range(101, 121),
    )
    await app.runtime.run_overnight_batch()
    assert app.publisher.published_ids == list(range(101, 121))
    assert app.state.load_required() == Checkpoint(120)
```

- [ ] **Step 2: Test 07:00–08:00 handoff**

Assert the 07:00 batch commits its maximum ID, the 08:00 startup fetches only later IDs, and the listener opens after that second commit.

- [ ] **Step 3: Test micro-batch and immediate parity**

Run identical messages through both policies and assert equal processed IDs, finding accounting, delivery count semantics, and final checkpoint.

- [ ] **Step 4: Run the full suite and commit**

```bash
uv run pytest -q -p no:cacheprovider
git add tests/test_runtime_acceptance.py tests/test_acceptance.py
git commit -m "test: prove triggered and realtime runtime contracts"
```

---

## Plan Completion Gate

On a Linux verification host:

```bash
uv run pytest -q
uv run python -m mti_digest validate --config config/production.toml
uv run python -m mti_digest compile-deployment --config config/production.toml --output /tmp/mti-units
systemd-analyze verify /tmp/mti-units/*
sudo ./deploy.sh sync
sudo ./deploy.sh check
```

Record generated calendars, unit verification, staged activation, rollback test, and one dry-run manifest before enabling realtime production mode.
