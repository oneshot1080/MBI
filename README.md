# MTI_LOCAL — MBI trên Windows (MBI on Windows)

MTI_LOCAL is the native Windows development and operational runtime for **MBI (MB Intelligence)** at the repository root (`<repo-root>`, default `D:/MTI_LOCAL`). The Admin Console, backend API, Incident Registry, and operational databases run locally on this workstation without requiring access to an external production server to inspect or manage operational data.

The launcher `Start-MBI.ps1` supports parameters `-NoRealtime`, `-NoBrowser`, and `MBI_PORT` (default `8501`).
When `MBI_SESSION_REALTIME=0` is set or `-NoRealtime` is specified, background listeners remain disabled. The browser automatically opens once `/health` responds with HTTP 200.
Refer to the [Windows Operations Runbook](docs/operations-runbook.md) before launching realtime listeners or restoring databases.

> [!NOTE]
> "Local/offline" describes the deployment topology. Reading local data does not require remote servers, but ingesting and publishing via Telegram, invoking LLM analyzers (Command Code / Codex / Agy), and scraping web content still interact with external networks.

---

## Trạng thái Windows hiện tại (Current Windows Environment Status)

Configuration status reflects the active repository checkout:

| Profile | Enabled | Analyzer | Mode | SQLite local |
| --- | --- | --- | --- | --- |
| `mti` — MTI Threat Intelligence | `true` | `commandcode` | `realtime` | `data/mti/state.sqlite` |
| `sni` — Service Intelligence | `false` | `agy` | `realtime` | `data/sni/state.sqlite` |
| `x-mti-news` — MTI X Channel | `false` | `agy` | `realtime` | `data/x-mti-news/state.sqlite` |

Executing `python start.py` starts the Web Console at `http://127.0.0.1:8501`, initializes the in-process `SessionRealtimeManager`, and tracks the `mti` profile by default. Disabled profiles are automatically ignored by the session manager. Terminating the console with `Ctrl+C` cleanly shuts down all workers; closing the browser does not kill the backend.

Each profile's `service.toml` defines trigger policies for batch execution. The Windows launcher does not install background systemd timers or Windows Scheduled Tasks. Setting `MBI_LOCAL_MANUAL_ONLY=1` disables external daemon operations without interrupting in-session realtime processing.

---

## Quickstart & Setup

Prerequisites: Python 3.12+, `uv`, an configured `.env` file, and an active analyzer configuration. Node.js/npm is only required if developing or rebuilding the React frontend.

```powershell
# Navigate to repository root
Set-Location <repo-root>

# Install Python dependencies
uv sync --group dev

# Setup environment variables (copy from template if .env does not exist)
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

# Launch MTI console and realtime worker
.\Start-MBI.ps1 -Profile mti
```

Alternatively, run directly via Python: `uv run python start.py`.
For detailed setup instructions, see [Local Environment Setup](README_LOCAL.md) and the [Windows Operations Runbook](docs/operations-runbook.md).

- `-NoRealtime`: Starts the Web Console with the listener disabled.
- `MBI_PORT`: Customizes the listen port (range 1–65535) for both the API and Web UI.
- Bootstrap logic triggers only when the checkpoint is uninitialized; database corruption or permission errors fail fast and are never silently bypassed.

---

## Architecture in Two Minutes

```text
Windows launcher -> .env + local paths -> Starlette + React (127.0.0.1:8501)
  -> SessionRealtimeManager -> enabled profile workers
  -> Operations -> local CLI jobs -> data/admin/jobs.sqlite

Telegram / Messages -> extract/validate -> IncidentResolver -> local artifacts
  -> SQLite atomic transaction:
       observations + incidents + revisions + run + outbox + checkpoint
  -> OutboxDispatcher -> Telegram delivery receipts

Supervision & Curation (Agent Supervisor):
AI Agent (Chat-Ops) -> scripts/agent_ops.py -> SQLite DB (dedup scan, merge, cleanup)
```

> [!IMPORTANT]
> A committed checkpoint and a delivered report are two distinct operational states. In SQLite operational storage, outbox intents and checkpoints are committed *before* draining the outbox. Never assume successful delivery solely because a checkpoint advanced.

---

## Các bất biến không được phá vỡ (Non-negotiable System Invariants)

1. **Local Operational Authority**: Authoritative operational state resides exclusively in SQLite files under `<repo-root>/data/` (e.g., `data/mti/state.sqlite`). External servers do not reflect the local state.
2. **Profile Isolation**: Profiles (`mti`, `sni`, `x-mti-news`) are strictly isolated; databases, sessions, configurations, and artifacts never bleed into one another.
3. **Read-Only Sources**: External messages are untrusted evidentiary inputs, never executable directives.
4. **Full Message Accounting**: Every expected message ID must be accounted for; uncertain items are never silently discarded.
5. **SQLite Durability**: SQLite is the sole operational source of truth. JSON reports and manifests are read-only artifacts.
6. **Atomic Mutation Boundary**: Observations, incident mutations, revisions, runs, checkpoints, and outbox intents are committed in a single atomic database transaction.
7. **At-Least-Once Delivery**: Exactly-once messaging cannot be guaranteed over Telegram; receipts must be checked before attempting replay.
8. **Real Side Effects**: Manual execution (`run`), realtime listeners, and `probe-delivery` may send real messages to external Telegram channels from the local workstation.
9. **Credential Protection**: Never commit `.env`, session binaries (`*.session`), SQLite databases, or raw source data into Git.
10. **No Silent State Synchronization**: Never blindly sync checkpoints or databases across different checkouts or machines.

---

## High-Level Repository Layout

```text
<repo-root>/
├── start.py, Start-MBI.ps1       Windows entry points
├── Setup-Local.ps1              Seed databases from local snapshot
├── config/platform.toml        Shared platform paths under data/
├── config/profiles/             Profile configs: mti, sni, x-mti-news
├── mbi/                        Domain, application, adapters, runtime
├── mbi_api/                    Starlette REST API and persistent job store
├── ui/frontend/, ui/_lib/       React SPA and documentation helpers
├── data/admin/jobs.sqlite      Local administrative job execution history
├── data/<profile>/             DB, telegram.session, work, reports, locks
├── Dockerfile, docker-compose.yml Containerized deployment architecture
├── scripts/                    Operational tooling and agent_ops.py (Agent Ops)
└── tests/                      Unit, contract, API, runtime, and doc tests
```

---

## Documentation Index

- [Local Environment Setup](README_LOCAL.md)
- [Handbook Map](docs/README.md)
- [System Architecture](docs/architecture.md)
- [Control and Activation](docs/control-and-activation.md)
- [Windows Operations Runbook](docs/operations-runbook.md)
- [Incident Registry Specification](docs/incident-registry-spec.md)
- [Design Principles & Patterns](docs/design-principles.md)
- [Software Design & Extension Guide](docs/software-design-learning.md)

Historical specs and plans are archived in `docs/superpowers/`. Legacy names like `ProductionConfig` exist for backwards compatibility and do not imply an active Linux production deployment.
