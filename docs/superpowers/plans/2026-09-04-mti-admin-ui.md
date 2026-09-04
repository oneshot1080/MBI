# MTI Admin UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a Tailscale-only Streamlit console that safely operates and explains the MTI production system on postmarketOS.

**Architecture:** The UI is a thin Streamlit adapter over the typed configuration loader, CLI, deployment compiler, and a small explicit privileged-command boundary. A Git-backed configuration transaction validates, commits, audits, deploys, and then activates mode-owned units. All browser output passes through one redaction boundary.

**Tech Stack:** Python 3.12, Streamlit 1.63, pytest, Streamlit AppTest, TOML, Git, systemd, Tailscale, uv, Ruff, mypy.

## Global Constraints

- Bind Streamlit to the postmarketOS Tailscale address only; never `0.0.0.0`.
- Trust the two-node Tailnet; do not add app credentials, public proxying, or arbitrary shell execution.
- Run the UI as `mti-admin`, never root; root access is an allowlisted argument-vector wrapper only.
- Never render secret values, raw message text, source/destination identifiers, session data, or unsafe subprocess output.
- Keep `triggered` and `realtime` as equal first-class modes.
- Use `deploy.sh sync` before every scheduled or immediate configuration activation.
- Use Streamlit-native controls/theme, Material icons, sentence case, forms, stable keys, and AppTest.
- Preserve the existing uncommitted `ui/` prototype only where it satisfies this plan; do not commit it wholesale.

---

## File Structure

| Path | Responsibility |
| --- | --- |
| `ui/streamlit_app.py` | Tailscale-safe entrypoint, shared state, navigation, theme. |
| `ui/_lib/contracts.py` | Immutable UI request/result/value types. |
| `ui/_lib/redaction.py` | Single browser-output and diff redaction boundary. |
| `ui/_lib/checkout.py` | Declared-bundle reads, atomic writes, validation, Git commit/revert. |
| `ui/_lib/audit.py` | Append-only sanitized operator audit events. |
| `ui/_lib/operations.py` | Fixed command registry and mode-aware activation decisions. |
| `ui/_lib/docs.py` | Contextual handbook map and safe Markdown search. |
| `ui/app_pages/*.py` | Direct Streamlit page scripts. |
| `scripts/mti_admin_privileged.py` | Root-owned, argument-validated privileged wrapper. |
| `systemd/mti-admin.service` | Tailscale-bound, hardened UI service. |
| `systemd/mti-admin.sudoers` | Exact `mti-admin` sudo permission. |
| `tests/ui/*.py` | Pure, AppTest, checkout, and integration coverage. |

### Task 1: Reconcile the prototype and establish safe UI foundations

**Files:**
- Create: `ui/_lib/contracts.py`, `ui/_lib/redaction.py`, `tests/ui/test_redaction.py`
- Modify: `ui/streamlit_app.py`, `ui/_lib/cli_runner.py`, `pyproject.toml`, `scripts/validate_quality.py`, `tests/architecture/test_quality_gate_wiring.py`

**Consumes:** Existing `mti_digest.cli.CliDependencies` and the retained prototype.

**Produces:** `UiResult`, `redact_text()`, `redact_mapping()`, and a UI-compatible quality gate.

- [ ] **Step 1: Inspect the retained prototype and write failing redaction tests.**

```python
def test_redact_text_removes_known_values() -> None:
    result = redact_text("token=abc123", {"MTI_BOT_TOKEN": "abc123"})
    assert "abc123" not in result
    assert "[redacted]" in result
```

- [ ] **Step 2: Run the focused test.**

Run: `uv run pytest tests/ui/test_redaction.py -q -p no:cacheprovider`

Expected: FAIL because `ui._lib.redaction` does not exist.

- [ ] **Step 3: Add the minimal safe contracts and redaction implementation.**

```python
@dataclass(frozen=True, slots=True)
class UiResult:
    exit_code: int
    stdout: str
    stderr: str

def redact_text(text: str, secrets: Mapping[str, str], forbidden: Iterable[str] = ()) -> str:
    result = text
    for value in (*secrets.values(), *forbidden):
        if value:
            result = result.replace(value, "[redacted]")
    return result

def redact_mapping(values: Mapping[str, object], secrets: Mapping[str, str]) -> dict[str, str]:
    return {key: redact_text(str(value), secrets) for key, value in values.items()}
```

Make `run_cli()` return `UiResult` with both streams redacted. Replace the prototype's direct `st.code` output paths with this one adapter. Keep `streamlit>=1.63,<2` in the `dev` group and include `ui/**/*.py` in Ruff/mypy quality commands.

- [ ] **Step 4: Run focused checks.**

Run: `uv run pytest tests/ui/test_redaction.py tests/ui/test_lib.py -q -p no:cacheprovider`

Expected: PASS.

- [ ] **Step 5: Commit the foundation.**

```bash
git add ui pyproject.toml uv.lock scripts/validate_quality.py tests/ui tests/architecture/test_quality_gate_wiring.py
git commit -m "feat: establish safe admin UI foundation"
```

### Task 2: Implement Git-backed configuration transactions and audit records

**Files:**
- Create: `ui/_lib/checkout.py`, `ui/_lib/audit.py`, `tests/ui/test_checkout.py`, `tests/ui/test_audit.py`
- Modify: `ui/_lib/config_bundle.py`, `ui/app_pages/config_bundle.py`

**Consumes:** `load_production_config(path, environ)`, the declared includes in `config/production.toml`, and `UiResult`.

**Produces:** `ConfigChange`, `save_config_change()`, `revert_config_change()`, and `append_audit_event()`.

- [ ] **Step 1: Write failing isolated-checkout tests.**

```python
def test_save_config_change_validates_commits_and_audits(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    change = save_config_change(checkout, "service.toml", valid_service_toml(), environ)
    assert change.commit
    assert "Ui-Action: config-save" in git_show(checkout, change.commit)
    assert (checkout / "admin-audit.jsonl").read_text(encoding="utf-8")

def test_invalid_change_never_touches_active_bundle(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    before = (checkout / "config" / "service.toml").read_text(encoding="utf-8")
    with pytest.raises(ConfigError):
        save_config_change(checkout, "service.toml", "[service]\nmode = 'invalid'\n", environ)
    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == before
```

- [ ] **Step 2: Run the focused test.**

Run: `uv run pytest tests/ui/test_checkout.py tests/ui/test_audit.py -q -p no:cacheprovider`

Expected: FAIL because the transaction API does not exist.

- [ ] **Step 3: Implement declared-file validation and atomic commit behavior.**

```python
def save_config_change(checkout: Path, member: str, content: str, environ: Mapping[str, str]) -> ConfigChange:
    staged = stage_config_copy(checkout / "config")
    target = declared_member(staged / "production.toml", member)
    validate_toml(content)
    atomic_write(target, content)
    config = load_production_config(staged / "production.toml", environ)
    atomic_write(checkout / "config" / member, content)
    commit = git_commit(checkout, member, config.bundle_hash)
    append_audit_event(checkout, AuditEvent.config_saved(member, commit, config.bundle_hash))
    return ConfigChange(member=member, commit=commit, bundle_hash=config.bundle_hash)
```

Require a pre-write timestamped backup, use Git argument lists rather than a shell, reject undeclared/symlinked files, and implement rollback only with `git revert <commit>`.

- [ ] **Step 4: Add the Config page form.**

Render an editable declared TOML member, a redacted unified diff, typed-validation result, activation selector, and a confirmation checkbox. Do not write until `st.form_submit_button("Save validated change")` and confirmation are both true.

- [ ] **Step 5: Run focused checks and commit.**

Run: `uv run pytest tests/ui/test_checkout.py tests/ui/test_audit.py tests/ui/test_streamlit_app.py -q -p no:cacheprovider`

Expected: PASS.

```bash
git add ui tests/ui
git commit -m "feat: add audited configuration transactions"
```

### Task 3: Add the allowlisted privileged-operation and mode-aware activation boundary

**Files:**
- Create: `ui/_lib/operations.py`, `scripts/mti_admin_privileged.py`, `tests/ui/test_operations.py`, `tests/ui/test_privileged_runner.py`
- Modify: `ui/app_pages/operations.py`, `deploy.sh`

**Consumes:** `ProductionConfig.service.mode`, `SystemdCompiler`, `deploy.sh sync`, and sanitized audit events.

**Produces:** `OperationSpec`, `ActivationMode`, `activation_command()`, and root wrapper action validation.

- [ ] **Step 1: Write failing mode-matrix tests.**

```python
def test_realtime_immediate_refuses_outside_active_window() -> None:
    decision = activation_command(realtime_config(), ActivationMode.IMMEDIATE, time(21, 0))
    assert decision.allowed is False
    assert "active window" in decision.reason

def test_triggered_immediate_syncs_then_starts_one_batch() -> None:
    decision = activation_command(triggered_config(), ActivationMode.IMMEDIATE, time(9, 0))
    assert decision.argv == ("sync", "start-triggered")
```

- [ ] **Step 2: Run the tests.**

Run: `uv run pytest tests/ui/test_operations.py tests/ui/test_privileged_runner.py -q -p no:cacheprovider`

Expected: FAIL because no operation registry exists.

- [ ] **Step 3: Implement a closed registry and wrapper.**

```python
ALLOWED_ACTIONS = frozenset({"sync", "start-triggered", "start-realtime", "status"})

def main(argv: Sequence[str]) -> int:
    action = parse_exact_action(argv, ALLOWED_ACTIONS)
    if action == "sync":
        return run(("/home/user/SNI/deploy.sh", "sync"))
    if action == "start-triggered":
        return run(("systemctl", "start", "mti-digest.service"))
    return run(("systemctl", "start", "mti-digest-realtime.service"))
```

Use `subprocess.run(argv, shell=False, check=False)`. Install this script as root-owned `/usr/local/libexec/mti-admin-privileged`; never execute the runtime copy with elevated rights. `sync` always precedes activation. For realtime scheduled activation, deploy and leave the compiler-generated start timer in control. For realtime immediate activation, validate server-local time against the configured active window before the wrapper is called.

- [ ] **Step 4: Replace page-local subprocess calls.**

The Operations and Maintenance pages must select an `OperationSpec` from the registry, show its exact argv/impact, require its configured confirmation, and append a sanitized audit event. Remove all user-controlled executable, script, or path construction.

- [ ] **Step 5: Run focused checks and commit.**

Run: `uv run pytest tests/ui/test_operations.py tests/ui/test_privileged_runner.py tests/test_operations.py -q -p no:cacheprovider`

Expected: PASS.

```bash
git add ui scripts/mti_admin_privileged.py deploy.sh tests/ui
git commit -m "feat: add mode-aware admin operations"
```

### Task 4: Complete the Streamlit pages and contextual Docs experience

**Files:**
- Create: `ui/_lib/docs.py`, `ui/app_pages/docs.py`, `tests/ui/test_docs.py`
- Modify: `ui/streamlit_app.py`, all existing `ui/app_pages/*.py`, `tests/ui/test_streamlit_app.py`

**Consumes:** `OperationSpec`, `ConfigChange`, `redact_text()`, and tracked Markdown under `docs/`.

**Produces:** `DocEntry`, `search_docs()`, and seven navigable AppTest pages.

- [ ] **Step 1: Write failing documentation mapping tests.**

```python
def test_checkpoint_docs_link_to_runbook() -> None:
    entry = docs_for("overview.checkpoint")
    assert entry.path == Path("docs/operations-runbook.md")
    assert entry.heading == "## 3. Kiểm tra sức khoẻ hằng ngày"
```

- [ ] **Step 2: Run the Docs and navigation tests.**

Run: `uv run pytest tests/ui/test_docs.py tests/ui/test_streamlit_app.py -q -p no:cacheprovider`

Expected: FAIL because the Docs mapping/page is absent.

- [ ] **Step 3: Implement the pages using the approved operational-console design.**

```python
DOCS = {
    "overview.checkpoint": DocEntry(
        path=Path("docs/operations-runbook.md"),
        heading="## 3. Kiểm tra sức khoẻ hằng ngày",
        summary="Checkpoint is the latest durably recorded source position.",
    )
}
```

Keep the approved sidebar groups: Monitor (Overview, Incidents, Reports and manifests), Control (Config bundle, Operations, Maintenance), Learn (Docs). Render only redacted reports/manifests. Docs search reads committed Markdown only and every displayed parameter/action has a stable contextual-help ID.

- [ ] **Step 4: Add AppTest interaction coverage.**

```python
at = AppTest.from_file("ui/streamlit_app.py").run()
at.switch_page("app_pages/docs.py").run()
assert not at.exception
assert "Checkpoint" in at.markdown[0].value
```

- [ ] **Step 5: Run UI checks and commit.**

Run: `uv run pytest tests/ui -q -p no:cacheprovider`

Expected: PASS.

```bash
git add ui tests/ui
git commit -m "feat: complete admin console pages and docs"
```

### Task 5: Package the postmarketOS service and privilege policy

**Files:**
- Create: `systemd/mti-admin.service`, `systemd/mti-admin.sudoers`, `tests/operations/test_mti_admin_service.py`
- Modify: `deploy.sh`, `docs/operations-runbook.md`, `docs/architecture.md`

**Consumes:** root wrapper and `ui/streamlit_app.py` from Tasks 1-4.

**Produces:** a hardened service bound to an environment-provided Tailscale IP and an installable least-privilege policy.

- [ ] **Step 1: Write failing artifact tests.**

```python
def test_admin_service_is_tailscale_bound_and_hardened() -> None:
    unit = (ROOT / "systemd/mti-admin.service").read_text(encoding="utf-8")
    assert "--server.address=${MTI_ADMIN_TAILSCALE_IP}" in unit
    assert "User=mti-admin" in unit
    assert "ProtectSystem=strict" in unit
    assert "NoNewPrivileges=true" not in unit  # sudo needs setuid elevation
    assert "0.0.0.0" not in unit
```

- [ ] **Step 2: Run the artifact test.**

Run: `uv run pytest tests/operations/test_mti_admin_service.py -q -p no:cacheprovider`

Expected: FAIL because the admin service artifacts are absent.

- [ ] **Step 3: Add the service, sudoers policy, and deploy installation.**

```ini
[Service]
User=mti-admin
Group=mti-admin
EnvironmentFile=/etc/mti-admin/mti-admin.env
ExecStart=/var/lib/mti-digest/runtime/.venv/bin/streamlit run /var/lib/mti-digest/runtime/ui/streamlit_app.py --server.address=${MTI_ADMIN_TAILSCALE_IP} --server.port=8501
ProtectSystem=strict
```

Update `deploy.sh sync_dependencies()` to copy `ui/` and `docs/` into the runtime. Install the static service, root-owned `/usr/local/libexec/mti-admin-privileged`, and sudoers artifact only after validating ownership, mode `0750` for the wrapper, mode `0440` for sudoers, a non-empty non-`0.0.0.0` Tailscale address, and `visudo -cf`. The sudoers file enumerates exactly `sync`, `start-triggered`, `start-realtime`, and `status` arguments; it does not use a wildcard command rule. Document Tailscale ACL/firewall setup and the exact `mti-admin` installation procedure.

- [ ] **Step 4: Run artifact and deployment lifecycle tests.**

Run: `uv run pytest tests/operations/test_mti_admin_service.py tests/test_operations.py -q -p no:cacheprovider`

Expected: PASS.

- [ ] **Step 5: Commit deployment artifacts.**

```bash
git add systemd deploy.sh docs tests/operations
git commit -m "feat: package Tailscale admin service"
```

### Task 6: Run the complete verification and document the rollout evidence

**Files:**
- Modify: `docs/operations-runbook.md`, `docs/architecture.md`, `tests/docs/test_traceability.py`
- Verify: all files changed by Tasks 1-5.

**Consumes:** completed UI, service, docs, and all test suites.

**Produces:** deployable evidence for both `triggered` and `realtime` configurations.

- [ ] **Step 1: Add failing documentation traceability assertions.**

```python
assert "mti-admin.service" in architecture
assert "MTI_ADMIN_TAILSCALE_IP" in runbook
assert "realtime" in runbook
```

- [ ] **Step 2: Run the docs gate.**

Run: `uv run pytest tests/docs/test_traceability.py -q -p no:cacheprovider`

Expected: FAIL until the service boundary and both activation modes are documented.

- [ ] **Step 3: Document the production evidence checklist.**

Include: Tailscale listener verification, ACL/firewall peer verification, `systemctl status mti-admin.service`, config-save Git/audit evidence, scheduled and immediate triggered activation, scheduled and in-window immediate realtime activation, out-of-window realtime refusal, secret-redaction spot check, and rollback via `git revert`.

- [ ] **Step 4: Run the complete quality gate.**

Run: `uv run python scripts/validate_quality.py`

Expected: `development quality gate passed`.

- [ ] **Step 5: Inspect changed scope and commit.**

Run: `git diff --check && git status --short`

Run: GitNexus `detect_changes(scope="all")`

Expected: only expected UI, deployment, documentation, and test flows are affected.

```bash
git add docs tests/docs
git commit -m "docs: add admin UI operations runbook"
```

## Plan Self-Review

- **Spec coverage:** Tasks 1-4 cover the UI, safe rendering, config editing, operations, docs, audit, and both modes. Task 5 covers the Tailscale/service/sudo boundary. Task 6 covers rollout evidence and all validation.
- **Placeholder scan:** No unresolved markers or unspecified implementation steps remain.
- **Type consistency:** `UiResult`, `ConfigChange`, `OperationSpec`, `ActivationMode`, and `DocEntry` are introduced before dependent tasks use them.
