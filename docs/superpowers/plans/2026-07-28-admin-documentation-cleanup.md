# Administrator Documentation and Compatibility Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the administrator reading path, enforce documentation/config consistency, and remove compatibility code only after a stable release.

**Architecture:** Documentation mirrors the same architecture and schema used by the application. Cleanup is evidence-driven: consumers are migrated first, GitNexus confirms no dependents, and removal follows a production stability gate.

**Tech Stack:** Markdown, JSON Schema, pytest, GitNexus, systemd operational checks.

## Global Constraints

- Requires completion of the config/core and runtime/deployment plans.
- A new administrator must understand the system in approximately 15 minutes.
- Every documented config example must pass the production loader.
- Documentation changes ship with the contract they describe.
- Compatibility facades remain until GitNexus and text search show no consumers.
- No legacy unit or API is removed before one stable production release.
- Existing user changes in the worktree must remain untouched.

---

### Task 1: Complete the Architecture Reading Path

**Files:**
- Modify: `README.md`
- Create: `docs/README.md`
- Modify: `docs/architecture/system-overview.md`
- Create: `docs/architecture/dependency-rules.md`
- Create: `docs/architecture/runtime-modes.md`
- Create: `docs/architecture/data-and-control-flow.md`
- Create: `tests/docs/test_reading_path.py`

**Interfaces:**
- Consumes: Final package structure, ports, runtime states, and deployment flow.
- Produces: Root-to-detail reading path with verified links.

- [ ] **Step 1: Write a failing link and required-section test**

```python
def test_administrator_reading_path_exists() -> None:
    required = {
        ROOT / "README.md",
        ROOT / "docs/README.md",
        ROOT / "docs/architecture/system-overview.md",
        ROOT / "docs/architecture/runtime-modes.md",
        ROOT / "docs/configuration/reference.md",
        ROOT / "docs/operations/recovery.md",
    }
    assert all(path.exists() for path in required)


def test_system_overview_has_required_sections() -> None:
    text = overview().read_text(encoding="utf-8")
    for heading in (
        "## Purpose",
        "## Component Map",
        "## Runtime Modes",
        "## Delivery and Checkpoint Invariant",
        "## Reading Order",
    ):
        assert heading in text
```

- [ ] **Step 2: Write the root five-minute orientation**

The root README must answer:

1. What the system does.
2. Which production config it uses.
3. How triggered and realtime modes differ.
4. Which four documents to read first.
5. How to validate, deploy, inspect, and rollback.

- [ ] **Step 3: Write architecture documents**

Use explicit package names, public interfaces, sequence diagrams, runtime transitions, and forbidden dependency directions. Do not duplicate the full config reference.

- [ ] **Step 4: Verify and commit**

```bash
uv run pytest tests/docs/test_reading_path.py -q
git add README.md docs/README.md docs/architecture tests/docs/test_reading_path.py
git commit -m "docs: add administrator architecture reading path"
```

---

### Task 2: Document and Validate Configuration

**Files:**
- Create: `docs/configuration/reference.md`
- Create: `docs/configuration/scheduling.md`
- Create: `docs/configuration/examples.md`
- Create: `docs/configuration/examples/triggered.toml`
- Create: `docs/configuration/examples/realtime-micro-batch.toml`
- Create: `docs/configuration/examples/realtime-immediate.toml`
- Create: `tests/docs/test_config_examples.py`

**Interfaces:**
- Consumes: `config/schema.json`, semantic validator, and production settings.
- Produces: Copy-pasteable config examples proven by the production loader.

- [ ] **Step 1: Write a failing example-validation test**

```python
@pytest.mark.parametrize(
    "name",
    [
        "triggered.toml",
        "realtime-micro-batch.toml",
        "realtime-immediate.toml",
    ],
)
def test_documented_config_examples_are_valid(name: str) -> None:
    settings = load_settings(EXAMPLES / name, documentation_environment())
    assert settings.config_version == 1
```

- [ ] **Step 2: Write exact scheduling examples**

Triggered example uses structured weekdays and interval fields. Realtime examples use 07:00 overnight report, 08:00 start, 19:00 stop, Monday-to-Friday active days, and either immediate or configured micro-batch dispatch.

- [ ] **Step 3: Document field paths and failure messages**

For every config section, include type, required status, valid values, default policy if one exists, and one invalid example with the expected field-path error.

- [ ] **Step 4: Verify and commit**

```bash
uv run pytest tests/docs/test_config_examples.py tests/configuration -q
git add docs/configuration tests/docs/test_config_examples.py
git commit -m "docs: add validated production config reference"
```

---

### Task 3: Complete Operations and Recovery Runbooks

**Files:**
- Create: `docs/operations/deployment.md`
- Create: `docs/operations/monitoring.md`
- Create: `docs/operations/recovery.md`
- Create: `docs/operations/rollback.md`
- Modify: `docs/RUNBOOK.md`
- Create: `tests/docs/test_operations_docs.py`

**Interfaces:**
- Consumes: `deploy.sh`, CLI commands, manifest fields, generated units, and rollback paths.
- Produces: Exact administrator commands and decision tables.

- [ ] **Step 1: Test that documented commands remain real**

```python
def test_documented_cli_commands_exist() -> None:
    parser = create_parser()
    choices = next(
        action.choices
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    assert {"validate", "run", "status", "compile-deployment"} <= set(choices)
```

- [ ] **Step 2: Document normal operations**

Include exact commands for config validation, staged deployment, status, timer inspection, journal inspection, dry run, generated-unit inspection, and rollback.

- [ ] **Step 3: Add symptom-to-action recovery tables**

Cover source failure, Codex failure, partial delivery, delivered-uncommitted state, corrupt state, failed 19:00 flush, repeated realtime restart, invalid config, and failed unit verification.

- [ ] **Step 4: Verify and commit**

```bash
uv run pytest tests/docs/test_operations_docs.py tests/test_operations.py tests/test_production_readiness.py -q
git add docs/operations docs/RUNBOOK.md tests/docs/test_operations_docs.py
git commit -m "docs: add deployment recovery and rollback runbooks"
```

---

### Task 4: Document Extension Workflows and Architecture Decisions

**Files:**
- Create: `docs/extensions/add-source.md`
- Create: `docs/extensions/add-analyzer.md`
- Create: `docs/extensions/add-publisher.md`
- Create: `docs/extensions/add-runtime-mode.md`
- Create: `docs/extensions/add-rule.md`
- Create: `docs/architecture/decisions/001-hexagonal-monolith.md`
- Create: `docs/architecture/decisions/002-config-as-source-of-truth.md`
- Create: `docs/architecture/decisions/003-systemd-hybrid-runtime.md`
- Create: `tests/docs/test_extension_docs.py`

**Interfaces:**
- Consumes: Ports, registry APIs, config schema, shared contract tests, and runtime compiler.
- Produces: Exact checklists for extending the system without modifying use cases.

- [ ] **Step 1: Write a registry coverage test**

```python
def test_every_builtin_component_has_extension_documentation() -> None:
    registry = create_builtin_registry()
    assert registry.sources.names() == {"telegram"}
    assert (DOCS / "extensions/add-source.md").exists()
    assert (DOCS / "extensions/add-analyzer.md").exists()
    assert (DOCS / "extensions/add-publisher.md").exists()
```

- [ ] **Step 2: Document exact extension steps**

Each guide names the port, builder signature, registry call, schema branch, shared contract test, targeted verification command, documentation update, and deployment check.

- [ ] **Step 3: Record architecture decisions**

Each ADR contains context, decision, consequences, rejected alternatives, and conditions that would justify revisiting the decision.

- [ ] **Step 4: Verify and commit**

```bash
uv run pytest tests/docs/test_extension_docs.py tests/contracts -q
git add docs/extensions docs/architecture/decisions tests/docs/test_extension_docs.py
git commit -m "docs: add extension guides and architecture decisions"
```

---

### Task 5: Remove Compatibility Facades After the Stability Gate

**Files:**
- Modify: `mti_digest/config.py`
- Modify: `mti_digest/models.py`
- Modify: `mti_digest/cli.py`
- Modify: `mti_digest/pipeline.py`
- Modify: affected tests and imports identified by GitNexus

**Interfaces:**
- Consumes: One stable production release on the new config, composition, and runtime architecture.
- Produces: No obsolete top-level implementation modules or deprecated facades.

- [ ] **Step 1: Prove no consumers remain**

Run:

```bash
rg -n "from mti_digest\.(config|models|cli|pipeline) import|mti_digest\.(config|models|cli|pipeline)" mti_digest scripts tests
```

Run GitNexus upstream impact for each facade symbol. The removal gate requires zero production callers and only explicitly migrated tests.

- [ ] **Step 2: Write an import-removal test**

```python
def production_imports() -> set[str]:
    imports: set[str] = set()
    for path in (ROOT / "mti_digest").rglob("*.py"):
        if path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
    return imports


@pytest.mark.parametrize(
    "legacy_module",
    [
        "mti_digest.config",
        "mti_digest.models",
        "mti_digest.pipeline",
    ],
)
def test_legacy_module_is_not_used_by_production(legacy_module: str) -> None:
    assert legacy_module not in production_imports()
```

- [ ] **Step 3: Remove one facade per commit**

For each module:

1. Run impact analysis.
2. Update remaining imports.
3. Remove only the unused compatibility exports.
4. Run focused and full tests.
5. Run staged `detect_changes`.
6. Commit the single facade removal.

Use commit messages:

```text
refactor: remove legacy config facade
refactor: remove legacy model facade
refactor: remove legacy pipeline facade
```

- [ ] **Step 4: Re-index and verify architecture**

```bash
uv run pytest -q -p no:cacheprovider
node .gitnexus/run.cjs analyze
```

Confirm application/domain have no adapter imports and all registered implementations pass shared contracts.

---

## Final Program Gate

The complete refactor may be declared finished only after:

```bash
uv run pytest -q -p no:cacheprovider
uv run python -m mti_digest validate --config config/production.toml
uv run python -m mti_digest compile-deployment --config config/production.toml --output /tmp/mti-units
systemd-analyze verify /tmp/mti-units/*
sudo ./deploy.sh sync
sudo ./deploy.sh check
```

An administrator unfamiliar with the repository must then follow `README.md` and `docs/architecture/system-overview.md`, explain both runtime modes, identify the checkpoint invariant, locate the production config, and execute the documented validation and rollback commands without code-author assistance.
