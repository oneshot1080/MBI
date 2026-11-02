# Thiết lập MTI_LOCAL trên Windows (MTI_LOCAL Local Setup on Windows)

MTI_LOCAL runs natively on a local Windows development environment (default repository root `<repo-root>`, e.g., `D:/MTI_LOCAL`). All operational databases and working artifacts are kept locally under `data/`. This repository is an active, self-contained system—not merely a temporary fallback when a remote host disconnects.

For an overview, see the [Main README](README.md) and the [Windows Operations Runbook](docs/operations-runbook.md).

---

## Installation & Prerequisites (Cài đặt)

Ensure Python 3.12+ and `uv` are installed on your workstation.

```powershell
# Navigate to your local repository directory
Set-Location <repo-root>

# Synchronize virtual environment with development dependencies
uv sync --group dev
```

If you do not have a local `.env` file, copy it from `.env.example` and populate provider values (e.g., `COMMANDCODE_API_KEY` or `OPENAI_API_KEY`, Telegram API ID, API hash). Never commit credentials or API keys to version control.
- `mti` uses the `fallback` analyzer (with Command Code REST API / OpenAI / Codex).
- `sni` and `x-mti-news` default to `agy` but are disabled in active checkout.

Runtime paths are configured in `config/profiles/<profile>/runtime.toml`. When changing repository locations, update the paths accordingly.

---

## Dữ liệu và session (Data and Session Management)

Existing local data should be preserved across restarts. Seeding from a database snapshot is an optional initialization step and does not require connecting to an external production server or SSH.

Expected snapshot layout:

```text
<snapshot-path>/
├── mti/mti-state.sqlite
├── mti/telegram.session
├── sni/sni-state.sqlite
├── sni/telegram.session
├── x-mti-news/state.sqlite
└── x-mti-news/telegram.session
```

To initialize your local workspace from a snapshot directory:

```powershell
.\Setup-Local.ps1 -Snapshot <snapshot-path>
```

The script expects state files for all configured profiles. You can supply `-SessionFile` to replicate a single source Telegram session across profiles. Always stop active writers and create a backup before executing with `-Replace`. The script performs atomic file copies; snapshots must be consistent, with SQLite WAL files properly checkpointed before copying.

If a profile lacks a valid Telegram session, authenticate using dedicated interactive tooling; the launcher does not generate new Telegram credentials.
When an uninitialized checkpoint is detected, the realtime listener bootstraps at the latest channel message, deliberately ignoring the backlog. Database locks, permission errors, or file corruption will not trigger a bootstrap.

---

## Running MTI_LOCAL (Chạy)

Launch the MTI service and management console:

```powershell
.\Start-MBI.ps1 -Profile mti -NoBrowser
```

Access the Admin Console in your browser at `http://127.0.0.1:8501`.
Specifying multiple profiles (e.g., `-Profile mti,sni`) only activates secondary profiles if they are enabled in their respective `profile.toml` and have valid configurations and sessions.
Closing your web browser does not stop Python execution. Press `Ctrl+C` in your terminal to cleanly terminate the session.

- `-NoRealtime`: Starts the Web Console without initiating background realtime listeners.
- `MBI_PORT`: Customizes the bind port (range 1–65535) for both the backend API and frontend.
- Missing `.env` triggers a fatal exit code (2). Missing database or session files for selected profiles produces warnings and keeps the workers in degraded state.

---

## Cập nhật source thủ công (Manual Source Updates & Git Sync)

Code updates are synchronized using standard Git version control (`git remote`, `git fetch`, `git merge`, or `git cherry-pick`) rather than physical file-copying scripts. This guarantees full commit traceability and prevents inadvertently pulling in obsolete legacy artifacts.

When synchronizing changes across repositories or branches:
- Verify your working tree is clean before pulling (`git status`).
- Local environment files (`.env`) and operational databases under `data/` are excluded via `.gitignore` and remain preserved.
- When merging changes that introduce new profile configuration schema keys, inspect and merge TOML configuration bundles carefully.

---

## Topology & Relationship with Other Environments (Quan hệ với môi trường khác)

MTI_LOCAL does not use automated state replication, bi-directional sync, or remote pull/push mechanisms. Snapshots provide a one-way initial seed at a specific point in time. Checkpoints and delivery receipts are strictly local and are never reconciled across different MBI instances.

"Local" means independent local runtime and state storage. It does **not** disable outbound Telegram dispatching or substitute LLM analyzers with offline mocks unless explicitly configured for testing.
