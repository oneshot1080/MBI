# Runbook vận hành MTI_LOCAL trên Windows (MTI_LOCAL Operations Runbook on Windows)

## 1. Scope & Execution Parameters (Phạm vi)

MTI_LOCAL operations execute natively on a local Windows workstation at repository root `<repo-root>` (default: `D:/MTI_LOCAL`). All operational data and logs reside under `data/`. Do not use SSH, `deploy.sh`, or systemd commands to manage local Windows sessions.

- Setting `MBI_SESSION_REALTIME=0` or starting with `Start-MBI.ps1 -NoRealtime` opens the Admin Console with background realtime listeners disabled.
- The `MBI_PORT` parameter configures the listen port within range 1–65535 (default: `8501`). The launcher automatically waits for `/health` before launching the default browser.
- "Local" does not mean side-effect free: manual `run`, realtime processing, and `probe-delivery` can send real messages to external Telegram channels.

---

## 2. Setup & System Startup (Thiết lập và khởi động)

```powershell
# Navigate to repository root
Set-Location <repo-root>

# Sync development environment
uv sync --group dev

# Launch MTI console and realtime worker
.\Start-MBI.ps1 -Profile mti
```

Create `.env` from `.env.example` if it does not already exist; never overwrite an existing `.env`. A missing `.env` file causes the launcher to terminate with exit code 2. Missing profile databases, session files, or configs generate warnings in the console rather than hard crashes.
- Profile `mti` is enabled with analyzer `fallback` (supporting Command Code REST API / OpenAI / Codex).
- Profiles `sni` and `x-mti-news` are disabled by default.
- The Admin Console binds to `http://127.0.0.1:8501`. Use `-NoBrowser` to prevent automatic browser launch. Press `Ctrl+C` in your terminal to cleanly terminate the Python process.

### Console-Only Mode

To launch the Admin Console without enabling realtime message ingestion:

```powershell
.\Start-MBI.ps1 -NoRealtime
```

In Console-Only mode, manual administrative operations can still be triggered. The console holds an exclusive lock file at `data/admin/.console.lock` until all workers and jobs stop. Offline database restorations are rejected while this lock is active.

---

## 3. Kiểm tra sức khoẻ hằng ngày (Daily Health Checks)

Execute these operational health checks regularly:

```powershell
# Verify web API readiness
Invoke-RestMethod http://127.0.0.1:8501/health

# Verify realtime session worker status
Invoke-RestMethod http://127.0.0.1:8501/api/realtime/status

# List available profiles and their configured statuses
Invoke-RestMethod http://127.0.0.1:8501/api/profiles

# Comprehensive health check via Agent Ops (checkpoint lag, DB, API):
uv run python scripts/agent_ops.py health --profile mti
```

Understanding worker status from `/api/realtime/status`:
- `/health` only confirms that the Starlette HTTP server is responding.
- `active: true` confirms the `SessionRealtimeManager` is instantiated, but does not guarantee all workers are running without errors. Always verify per-profile status.
- Common worker `reason` states:
  - `listening`: Normal operational state; actively monitoring Telegram channels.
  - `analysis_failed`: Degraded state due to LLM errors or validation failures. Retries back off exponentially from 300 to 3600 seconds.
  - `catch_up_throttled`: Ingesting large historical backlogs in chunks of `max_catch_up_messages`, pausing 30 seconds between chunks. Messages are not lost; the checkpoint advances strictly after successful processing.
  - `retrying`: Transient source/network errors, retrying automatically every 5–60 seconds.

Inspecting SQLite databases and checkpoints locally (read-only):

```powershell
uv run python -c "import sqlite3; from pathlib import Path; p=Path('data/mti/state.sqlite').resolve(); c=sqlite3.connect(p.as_uri()+'?mode=ro', uri=True); c.execute('PRAGMA query_only=ON'); print('checkpoint:',c.execute('SELECT message_id, updated_at FROM checkpoint').fetchall()); print('decisions:',c.execute('SELECT decision, COUNT(*) FROM observations GROUP BY decision').fetchall()); print('outbox:',c.execute('SELECT status, COUNT(*) FROM delivery_outbox GROUP BY status').fetchall()); c.close()"
```

> [!WARNING]
> Do not use `immutable=1` on an active SQLite database with a WAL file. Never log or dump raw Telegram session files, secrets, or unprocessed source messages.

---

## 4. Code & Configuration Updates (Cập nhật code/config)

Review git status and diff before applying changes using standard Git workflows (`git status`, `git diff`). Never merge into a dirty working tree. Local `data/`, `secrets/`, and `.env` are git-ignored and remain protected. Local profile `runtime.toml` and `providers.toml` configurations are preserved.

After applying updates:
1. Run targeted validation tests.
2. If provider or runtime configurations changed, restart the session.
3. If frontend code in `ui/frontend/` was modified, rebuild static assets with `npm run build`.
4. Never manually edit checkpoint values or lock files to force a re-run.

---

## 5. Delivery Probe (Kiểm tra phát hành)

To test report generation and external delivery:
1. Open Admin Console -> Operations.
2. Select target profile and operation `probe-delivery`.
3. Review the delivery impact preview before confirming.

Executing `probe-delivery` dispatches a real test message and summary attachment to the configured Telegram destination, creating delivery receipts in the outbox.

---

## 6. Manual Jobs & Dry-Run Execution (Manual jobs và dry-run)

Background jobs record logs and return codes in `data/admin/jobs.sqlite`. Closing a browser tab does not terminate a running job.
Using dry-run allows you to test extraction, rules, and synthesis without committing checkpoints or publishing to Telegram:

```powershell
# Inspect CLI run capabilities
uv run python -m mbi run --help

# Run a dry-run extraction for profile mti
uv run python -m mbi run --profile mti --dry-run
```

---

## 7. Storage Paths & Data Layout (Đường dẫn state)

The default local development layout under repository root (`D:/MTI_LOCAL`):

| Store / Component | Path |
| --- | --- |
| MTI Operational Store | `data/mti/state.sqlite` |
| SNI Operational Store | `data/sni/state.sqlite` |
| X MTI Operational Store | `data/x-mti-news/state.sqlite` |
| Administrative Job Store | `D:/MTI_LOCAL/data/admin/jobs.sqlite` |
| Profile Telegram Session | `data/<profile>/telegram.session` |
| Working Artifacts, Reports, Locks | `data/<profile>/work`, `reports`, `locks` |

Profile `runtime.toml` defines the actual paths. Telegram session files and operational databases are distinct SQLite files with separate schemas and lifecycles.

---

## 8. Seeding from Snapshots (Seed snapshot)

`Setup-Local.ps1` can seed local databases from a verified snapshot directory. Always stop active processes before running with `-Replace`. The script copies files directly and does not reconcile conflicting checkpoints or in-flight receipts.

---

## 9. Exit Codes & Diagnostics (Exit code và hướng chẩn đoán)

MTI uses a standardized exit code taxonomy:

| Exit code | Failure Boundary | Root Cause & Diagnostic Focus |
| --- | --- | --- |
| 0 | Success | Completed successfully according to contract |
| 1 | Unclassified | Unhandled system exception or runtime crash |
| 10 | Config | Syntax errors in TOML, missing bundle members, invalid schema |
| 20 | State | Database connection error, schema mismatch, uninitialized checkpoint |
| 30 | Source | Telegram connection drop, invalid session, channel fetch error |
| 40 | Analyzer | LLM API timeout, HTTP 429 quota exhaustion, response parsing error |
| 50 | Validation / Accounting | Output failed JSON schema, missing message IDs in analysis |
| 60 | Delivery | Telegram bot publication failure, network timeout, rate limited |
| 75 | Lock Held | Another process holds the exclusive execution lock |

---

## 10. Lỗi config (Configuration Errors)

- Verify TOML syntax and types across all bundle files in `config/profiles/<id>/`.
- Ensure all local file paths exist and do not point to non-existent directories.
- Ensure secret variables defined in `providers.toml` are properly declared in `.env`.
- If an analysis run fails with `missing message ids`, inspect the extraction prompt, schema, and LLM output. Never loosen the accounting validator to bypass missing message IDs.

---

## 11. Telegram Source & Bootstrap Failures (Lỗi Telegram/bootstrap)

- Check network connectivity and Telegram session file validity.
- The realtime worker triggers bootstrap **only** when encountering `CheckpointNotInitialized`. Lock errors, database corruption, or permission issues will never trigger a bootstrap.
- Bootstrapping sets the checkpoint to the latest channel message, deliberately skipping historical backlog. Never delete a database to bypass network errors.

---

## 12. LLM Analyzer Errors (Command Code, Codex, Agy) (Lỗi Codex/Agy/OpenCode)

- When using the `fallback` analyzer, inspect `config/profiles/<id>/models.toml` and verify provider keys (e.g., `COMMANDCODE_API_KEY`).
- For CLI-based analyzers (Codex/Agy), verify binary availability using `Get-Command codex` or `Get-Command agy`.
- Review redacted execution logs for schema parsing errors or HTTP 429 rate limits. The fallback analyzer automatically cascades to secondary models upon quota exhaustion with a 300-second cooldown.

---

## 13. Port, Lock & Process Cleanup (Lock/cổng/shutdown)

If port 8501 is occupied or an exclusive lock is left behind:

```powershell
# Identify process using port 8501
Get-NetTCPConnection -LocalPort 8501 -ErrorAction SilentlyContinue | Select-Object OwningProcess

# Verify whether the process is an active Python instance before terminating
Get-Process -Id <OwningProcess>
```

Never delete `run.lock` while a background worker or writer process is running.

---

## 14. Lỗi state/checkpoint/manifest (State, Checkpoint, and Manifest Errors)

Always open operational databases with `mode=ro` when debugging. Never edit SQLite databases directly using a text editor.

For incident curation and deduplication, use the parameterized Chat-Ops tool `scripts/agent_ops.py` rather than manual database edits. JSON report files are generated artifacts and never override SQLite database authority.

---

## 15. Incident Registry Querying (Tra cứu registry)

- The Web Console provides full-text search, severity filtering, timezone localization, and detail inspection.
- The CLI provides `incident-status`, `incident-show`, and `incident-explain` commands. Always use `--profile <id>` or `--state-db` to query the correct local database.

### Rollout Evidence & Matcher Verification

The CLI commands `incident-status` and `incident-explain` facilitate reading the audit log. Policies declaring `incidents.mode = "shadow"` or `incidents.mode = "enforce"` must be verified against actual profile configurations prior to activation.

Quality gate prior to enabling a new matching algorithm: evaluate against a labeled sample set, verifying zero false merges, zero false splits, and **zero known false suppression decisions** on reviewed samples. If reverting a matching algorithm, roll back the matcher via compatible configuration; **do not roll operational state back to JSON**.

---

## 16. Outbox & Message Replay (Outbox/replay)

Checkpoints are committed before reports are delivered.
- Check the `delivery_outbox` table for pending, delivered, or ambiguous states.
- The dispatcher automatically drains pending outbox items upon subsequent runs. Never delete delivery receipts to force a message replay without verifying whether messages were already sent to Telegram.

---

## 17. Retention Policies (Retention)

- `retention.toml` governs the pruning of generated report artifacts and temporary files.
- Rule TTLs in `rules.toml` define the time correlation window for incident deduplication; they never delete historical incidents from the database.

---

## 18. Frontend Development Workflow (Frontend development)

The backend runs on port 8501. The Vite development server runs on port 5173, proxying API and `/health` requests to `http://127.0.0.1:8501`:

```powershell
# Navigate to frontend directory
Set-Location ui\frontend

# Install dependencies and start Vite dev server
npm ci
npm run dev

# Build production assets for backend serving
npm run build
```

---

## 19. Agent Operations & Incident Curation (`scripts/agent_ops.py`)

When addressing fragmented incidents or LLM misclassifications:

```powershell
# 1. Scan for duplicate/fragmented incidents over the last 72 hours (via CVE and TF-IDF)
uv run python scripts/agent_ops.py scan-duplicates --hours 72 --profile mti

# 2. Preview merging incidents (Dry-run)
uv run python scripts/agent_ops.py merge --canonical inc-071599 --merge-ids inc-071632 --profile mti

# 3. Execute canonical merge with automatic backup and vector re-indexing
uv run python scripts/agent_ops.py merge --canonical inc-071599 --merge-ids inc-071632 --execute --profile mti

# 4. Clean false incidents created from aggregate weekly/monthly news roundups
uv run python scripts/agent_ops.py clean-roundup --incident-id inc-069220 --execute --profile mti
```

---

## 20. Backup và restore state (State Backup and Restoration)

The Admin Console provides a **Backup State** function (Console -> Incidents -> Operations / Backup).
- The backup engine uses the online SQLite Backup API, records SHA256 hashes, schema versions, and checkpoint positions in a manifest, and validates restoration into a temporary directory.
- Profile operational state and administrative jobs are backed up as two independent files. Sessions and `.env` secrets are excluded.

### Offline Restoration

Restore procedures must only run when the Admin Console and all worker processes are completely stopped:

```powershell
# Restore profile operational database
uv run python scripts/restore_local_state.py --profile mti --backup data/mti/backups/<BACKUP>.sqlite --confirm-outbox-replay-risk

# Restore administrative job database
uv run python scripts/restore_local_state.py --profile admin-jobs --backup data/admin/backups/<JOBS-BACKUP>.sqlite --confirm-outbox-replay-risk
```

The restoration script verifies SHA256 integrity, schema compatibility, and ensures that active lock files are not held.

### Safe Online Backup Script

To create a timestamped backup of the MTI operational database without stopping writers:

```powershell
uv run python -c "import sqlite3; from datetime import datetime; from pathlib import Path; src=Path('data/mti/state.sqlite').resolve(); out=Path('data/backups')/datetime.now().strftime('%Y%m%d-%H%M%S-%f'); out.mkdir(parents=True); a=sqlite3.connect(src.as_uri()+'?mode=ro', uri=True); b=sqlite3.connect(out/'state.sqlite'); a.backup(b); print('Integrity:', b.execute('PRAGMA integrity_check').fetchone()[0]); b.close(); a.close(); print('Backup written to:', out)"
```

---

## 21. Safe Verification & Testing (Kiểm tra an toàn)

To verify the integrity of the documentation, runtime contracts, and API endpoints:

```powershell
uv run pytest tests/docs tests/ui/test_docs.py tests/test_local_runtime.py tests/test_session_realtime.py tests/api/test_local_profile_status.py -q
```

Running these test suites does not require active Telegram listeners, external LLM analyzers, or modifying operational databases.
`deploy.sh` and `systemd/` represent capability Linux kế thừa (legacy Linux capabilities), which are excluded from Windows local runtime.
`config/platform.toml` defines the shared local platform inventory; preserve it alongside profile configurations when backing up.
