# Cơ chế kiểm soát và kích hoạt (System Control and Activation Mechanisms)

## 1. Trạng thái Windows hiện tại (Current Windows Environment Status)

MTI_LOCAL executes on a Windows development workstation (default repository root `<repo-root>`, e.g., `D:/MTI_LOCAL`), with the management console available at `http://127.0.0.1:8501`. `start.py` initiates in-process realtime message processing for profile `mti` by default. In the repository configuration, `mti` is enabled while `sni` and `x-mti-news` are disabled, and all three define `service.mode = "realtime"`. Configuration files represent deployment intent; actual worker operational status must be inspected via the runtime API.

The environment variable `MBI_LOCAL_MANUAL_ONLY=1` disables external daemon integrations and returns an empty scheduled timer list, without disabling in-session realtime message listening. The Windows launcher does not register systemd timers or Windows Scheduled Tasks.

---

## 2. Control Planes (Các mặt phẳng kiểm soát)

### 2.1 Configuration control

Shared storage configurations originate in `config/platform.toml`. Profile-specific configurations reside in `config/profiles/<id>/`, encompassing `profile.toml`, `service.toml`, `runtime.toml`, `components.toml`, `providers.toml`, `rules.toml`, `schemas/`, and `prompts/`. Pre-existing system environment variables take precedence over values loaded from `.env`.

### 2.2 Profile control

The `enabled` boolean in `profile.toml` dictates whether a profile is initialized. When the system starts, `MBI_REALTIME_PROFILES` defines which profiles are tracked (default: `mti`). Toggling a profile's `enabled` state in the Web UI does not dynamically attach new tasks to a running session manager; a process restart is required for changes to take effect deterministically.

### 2.3 Runtime control

`SessionRealtimeManager` coordinates background worker tasks. The `RealtimeRuntime` engine manages message catch-up, channel listening, and micro-batch dispatching. Manual CLI invocations (`run`) are one-shot executions. Declaring `service.trigger` batch rules does not install automatic OS timers on Windows.

### 2.4 Activation control

Modifying configuration files and activating them in runtime are two separate operations. In Windows local development, restarting the session (`start.py` or `Start-MBI.ps1`) applies new provider and runtime configurations. In containerized deployments, restarting the container (`docker compose restart`) applies changes. While certain analysis policies reload per chunk, dynamic hot-reloading is not assumed for all parameters.

The Admin Runbook provides procedures for running in Console-Only mode (`-NoRealtime`), which launches the Starlette web console without initiating background message listeners.

### 2.5 State control

Profile SQLite databases store checkpoints, raw observations, incident entities, rule snapshots, and outbox intents. The administrative job database (`data/admin/jobs.sqlite`) exclusively tracks job history. File-based reports or job exit statuses never substitute for committed database receipts.

### 2.6 Operator control

Administrative operations execute via an allowlisted registry scoped to a specific profile. Mutating commands such as `run`, `probe-delivery`, `bootstrap`, and incident `merge`/`split` execute real actions on the local machine. Operators must review the displayed impact preview before confirming operations.

---

## 3. Vòng đời config (Configuration Lifecycle)

```text
Load TOML -> Schema Validation -> Dependency Build -> Process Ingestion -> Persist Policy Snapshot
```

The Web API provides configuration and profile transactions with secret-safe diff generation and audit logging. Saving a configuration locally updates the file on disk; it does not automatically commit to Git, deploy to a remote host, or restart running processes.

Source updates should be synchronized using standard Git workflows (`git merge`, `git cherry-pick`). Always inspect diffs (`git diff`) before applying changes, and never execute merges on a dirty working tree.

---

## 4. In-Session Activation & Worker Lifecycle (Cơ chế kích hoạt theo phiên)

1. The launcher configures target profiles and executes `start.py`.
2. The Uvicorn lifespan handler instantiates the `SessionRealtimeManager`.
3. Profiles that are disabled or have invalid configurations are safely skipped with diagnostic warnings.
4. If a profile checkpoint is uninitialized (`CheckpointNotInitialized`), the worker automatically bootstraps to the latest channel message, ignoring historical backlog.
5. Workers retry failed network operations with backoff delays of 5–60 seconds.
6. Process termination (`Ctrl+C`) cancels all background asyncio tasks cleanly. Closing the browser window does not shut down the Python runtime.

---

## 5. Ma trận command và side effect (Command Matrix and Operational Side Effects)

CLI commands execute from the repository root scoped to a target profile. The launcher automatically sources `.env`; direct CLI calls require necessary environment variables to be present in the shell.

| Command / Action | Operational Scope & Side Effects |
| --- | --- |
| `status --profile <id>` | Read-only inspection of checkpoint and latest run |
| `incident-status --profile <id>` | Read-only listing of incident summaries |
| `incident-show --profile <id> --incident-id <id>` | Read-only detail view of a specific incident |
| `incident-explain --profile <id> --message-id <id>` | Read-only explanation of classification decisions |
| `validate --profile <id>` | Validates configuration and tool readiness; produces no reports |
| `run --profile <id> --dry-run` | Reads sources, invokes analyzer, outputs artifacts; does not commit checkpoint or deliver reports |
| `run --profile <id>` | Executes full pipeline, mutates local state, and may publish to Telegram |
| `realtime --profile <id>` | Launches standalone listener; avoid running concurrently with session worker |
| `bootstrap --profile <id>` | Initializes checkpoint to latest channel message, skipping backlog |
| `probe-delivery --profile <id>` | Generates and delivers an actual test message and attachment to Telegram |
| `merge` / `split` (Console or `agent_ops.py`) | Mutates incident identities, observations, revisions, and semantic vectors |
| `Setup-Local.ps1` | Copies initial seed snapshot; `-Replace` overwrites local destination data |

Inspect command arguments using `uv run python -m mbi <command> --help`.

---

## 6. Concurrency & Execution Locks (Lock và concurrency)

Each profile maintains execution locks under `data/<profile>/locks/run.lock`. The presence of a lock file does not automatically mean the lock is active; file-level locks use platform-specific acquisition. Never delete lock files while a writer process is actively running. Avoid starting duplicate listeners or maintenance writers on the same profile.

---

## 7. Transactional State & Message Delivery (Transaction và delivery)

SQLite commits observations, incident mutations, revisions, run records, outbox intents, and the updated checkpoint within a single atomic transaction. Once committed, the outbox dispatcher drains pending messages to Telegram and records delivery receipts. A committed checkpoint indicates that messages were durably ingested; delivery receipts must be inspected to verify external transmission.

---

## 8. Profile Lifecycle in Admin Console (Profile lifecycle qua Admin Console)

The Admin Console provides unified workspaces for Configuration, Rules, Incidents, Operations, Reports, and Profile Deletion preflight. When generating new profiles, adjust runtime paths to the local layout (`data/<id>/...`) and configure session credentials before running. The session manager only initializes profiles declared at startup.

---

## 9. Manifest như cơ chế kiểm soát trạng thái (Manifests as State Control Mechanisms)

Authoritative run history is recorded in the SQLite `runs` table; JSON report files serve as diagnostic artifacts. Job statuses do not replace delivery receipts. Cross-reference run IDs, message IDs, policy snapshot hashes, and outbox statuses when auditing batch integrity.

---

## 10. Provider Network Boundaries (Provider và mạng)

MTI_LOCAL operates independently of remote hosting infrastructure. However, Telegram channel ingestion, Bot API dispatch, LLM analyzers (Command Code, Codex, Agy), and web scrapers each establish distinct external network connections. A healthy HTTP API status (`/health`) does not guarantee that external third-party network providers are reachable.

---

## 11. Restarts & Recovery Procedures (Restart và recovery)

When troubleshooting:
1. Stop running workers and writers.
2. Protect and back up current state files.
3. Apply focused code or configuration changes.
4. Restart the service.

Code and configuration updates do not automatically alter the database. Never roll back an operational database simply to revert a configuration file.

---

## 12. Local Launcher Constraints (Giới hạn launcher)

- The `-NoRealtime` flag allows opening the Web Console without background message listeners.
- Readiness warnings indicate missing non-critical assets (e.g., secondary profile sessions) without halting the entire console.
- Keep repository paths consistent with local configuration declarations.

---

## 13. System State Verification (Bằng chứng xác nhận)

- API responsiveness: `http://127.0.0.1:8501/health`
- Worker status: `http://127.0.0.1:8501/api/realtime/status`
- Profile enablement: `config/profiles/<id>/profile.toml`
- Job execution logs: `data/admin/jobs.sqlite`
- Checkpoints & Outbox: `data/<profile>/<profile>-state.sqlite`

Never rely on remote server states to verify the health of local development instances.

---

## 14. Incident mode shadow/enforce và rollback (Incident Mode: Shadow / Enforce and Rollback)

Configured in `config/profiles/<id>/incidents.toml`:
- `shadow`: Computes and records deduplication decisions in the audit log without suppressing reports; uncertain decisions fail open.
- `enforce`: Applies suppression logic according to matching policies, updating incident entities and delivery outbox projections.
- Deduplication TTLs define correlation windows, not data retention limits. Transitioning modes requires auditing policy snapshots and outbox states as outlined in the [Windows Operations Runbook](operations-runbook.md).
