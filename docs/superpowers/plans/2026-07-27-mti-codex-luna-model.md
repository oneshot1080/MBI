# MTI Fixed Codex Luna Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run every MTI Codex command with `gpt-5.6-luna` and validate its availability before scheduled runs.

**Architecture:** The TOML `[codex]` section owns a non-empty model string. `CodexConfig` exposes it and both the runner and readiness probe append it as `--model`.

**Tech Stack:** Python, TOML, pytest, Codex CLI.

## Global Constraints

- The committed model value is exactly `gpt-5.6-luna`.
- Invocation code has no hard-coded model name.
- Existing ephemeral, read-only and schema controls remain unchanged.

---

### Task 1: Model configuration

**Files:**
- Modify: `mti_digest/models.py`, `mti_digest/config.py`, `config/mti_digest_rules.toml`
- Test: `tests/test_config.py` and fixtures which construct `CodexConfig`

**Interfaces:** Produces `CodexConfig(binary: Path, model: str, timeout_seconds: int, max_attempts: int)`.

- [ ] **Step 1: Write a failing configuration test**

```python
assert config.codex.model == "gpt-5.6-luna"
```

- [ ] **Step 2: Verify the failure**

Run: `pytest tests/test_config.py::test_committed_mti_rules_load_with_stable_ids_defaults_and_references -v`

Expected: FAIL because `model` does not exist.

- [ ] **Step 3: Write the minimal implementation**

Add `model: str` to `CodexConfig`, permit and read `model` in the `[codex]` parser through `_string`, and set `model = "gpt-5.6-luna"` in TOML. Update every `CodexConfig(...)` fixture.

- [ ] **Step 4: Verify the test passes**

Run: `pytest tests/test_config.py::test_committed_mti_rules_load_with_stable_ids_defaults_and_references -v`

Expected: PASS.

### Task 2: Runtime and readiness command

**Files:**
- Modify: `mti_digest/codex.py`, `mti_digest/cli.py`
- Test: `tests/test_codex.py`, `tests/test_cli.py`

**Interfaces:** Consumes `config.codex.model`; produces Codex commands containing `--model gpt-5.6-luna`.

- [ ] **Step 1: Write failing command tests**

```python
assert command[command.index("--model") + 1] == "gpt-5.6-luna"
```

Add it to the runner and readiness-probe command tests.

- [ ] **Step 2: Verify failures**

Run: `pytest tests/test_codex.py::test_codex_command_is_noninteractive_and_isolated tests/test_cli.py::test_codex_auth_probe_is_bounded_schema_constrained_and_noninteractive -v`

Expected: FAIL because commands do not yet contain `--model`.

- [ ] **Step 3: Write minimal implementation**

Add `"--model", self.config.codex.model` to `CodexRunner._invoke()`. Change `_check_codex_auth()` to accept `model`, add `"--model", model`, and pass `config.codex.model` from its runtime-validation caller.

- [ ] **Step 4: Verify focused tests pass**

Run: `pytest tests/test_codex.py::test_codex_command_is_noninteractive_and_isolated tests/test_cli.py::test_codex_auth_probe_is_bounded_schema_constrained_and_noninteractive -v`

Expected: PASS.

### Task 3: Regression and deployment verification

**Files:** No additional source changes.

- [ ] **Step 1: Run regression tests**

Run: `pytest tests/test_config.py tests/test_codex.py tests/test_cli.py tests/test_pipeline.py -v`

Expected: PASS.

- [ ] **Step 2: Inspect change scope before commit**

Run GitNexus `detect_changes({ repo: "SNI_BACKUP", scope: "all" })`.

Expected: only configuration, Codex invocation, and their tests are affected.

- [ ] **Step 3: Commit and deploy**

```bash
git add mti_digest/models.py mti_digest/config.py mti_digest/codex.py mti_digest/cli.py config/mti_digest_rules.toml tests/test_config.py tests/test_codex.py tests/test_cli.py tests/test_pipeline.py
git commit -m "feat: use Luna for MTI Codex analysis"
git push production master
```

- [ ] **Step 4: Verify production account and model access**

Run on the server: `sudo systemctl start mti-digest.service`, then inspect `journalctl -u mti-digest.service -n 100 --no-pager`.

Expected: no model-access or readiness failure.
