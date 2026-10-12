# MBI_local Windows Implementation Plan

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create `D:\MTI_LOCAL`, a fully independent, manual Windows fallback and development runtime for the `mti`, `sni`, and `x-mti-news` profiles.

**Architecture:** Clone the source into a separate Git repository with no remotes, then add only local runtime entrypoints and data isolation needed to operate it. `start.py` owns local environment setup and loopback-only Uvicorn startup; profile configuration points exclusively to `D:/MTI_LOCAL/data`. The existing ports, profile contracts, Console and CLI are reused; the analyzer gets one narrowly scoped Windows-local permission exception.

**Tech Stack:** Python 3.12+, uv, FastAPI/Uvicorn, SQLite, PowerShell, pytest, stdlib only.

**Spec:** `docs/superpowers/specs/2026-09-22-mbi-local-windows-design.md`

## Global Constraints

- `D:\MTI_LOCAL` is a Git repository, never a worktree, and has no production remote by default.
- The bundle contains exactly the `mti`, `sni`, and `x-mti-news` profiles, each with separate SQLite, Telegram session, work, report, lock and job-history paths under `D:/MTI_LOCAL/data`.
- Local execution is manual-only: no systemd, realtime loop, scheduler, Windows Task Scheduler, service, timer or deploy hook.
- `uv run start.py` is the only server entrypoint and must bind only `127.0.0.1:8501`.
- Telegram delivery remains enabled through each profile's existing publisher configuration.
- Secrets, sessions, database state, reports, `.env`, `data/`, `secrets/`, and `.git/` are never copied by source update and never committed.
- Snapshot setup never contacts production, never advances checkpoints and never sends Telegram.
- POSIX permission enforcement remains mandatory except when `MBI_LOCAL_WINDOWS=1` and the artifact is under the configured local data root; Linux production behavior must not change.
- Do not add dependencies. Use Python standard library and existing project dependencies.

## Review Focus

1. A stale or incomplete snapshot must stop before any destination state is replaced; each profile's required SQLite and session file must be named in the error.
2. A normal Windows process, a spoofed local flag, or an artifact outside the local data root must still be rejected by the analyzer guard.
3. A dirty local development repository or an update request containing a protected destination must not let `Update-From-MTI.ps1` overwrite source experiments, data, secrets, `.env`, or `.git`.
4. Operations must remain useful locally while Linux-only privileged/scheduled operations are neither advertised nor executable; profile status must say `Manual-only` rather than falsely reporting a systemd state.
5. Startup must fail deterministically for missing local profile artifacts but must not require a live Codex login merely to open the Admin Console.

---

## File Structure

All implementation work after Task 1 occurs in the independent `D:\MTI_LOCAL` repository. Paths below are relative to that repository.

```text
start.py                                  # Local-only entrypoint: env loading, readiness, loopback Uvicorn
mbi/local_runtime.py                      # Testable path/layout and readiness helpers for start.py
scripts/setup_local_snapshot.py           # Safe, testable snapshot validation/copy implementation
Setup-Local.ps1                           # Thin PowerShell wrapper for snapshot setup
scripts/update_local_source.py            # Safe, testable selected-source copier
Update-From-MTI.ps1                       # Thin PowerShell wrapper for source update
.env.example                              # Required local environment variable names only
config/profiles/*/runtime.toml             # Per-profile paths rooted in D:/MTI_LOCAL/data
config/profiles/x-mti-news/providers.toml # Local session and channel placeholders, no Linux path
mbi/adapters/analysis/{codex,opencode}.py # Conditional Windows-local artifact permission guard
ui/_lib/operations.py                     # Hide Linux-only operations in explicit local mode
mbi_api/routes/profiles.py                # Report Manual-only runtime state in local mode
tests/test_local_runtime.py                # Root, env, readiness and local paths
tests/test_local_snapshot.py               # Snapshot safety and mapping
tests/test_local_source_update.py          # Protected source synchronization
tests/test_codex.py                        # Codex local-Windows guard regression
tests/test_opencode.py                     # OpenCode local-Windows guard regression
tests/test_operations.py                   # Local operation visibility regression
tests/test_profile_routes.py               # Local profile status regression
README_LOCAL.md                            # Operator-only setup, restore, run and update guide
```

## Task 1: Create the isolated repository and local data skeleton

**Files:**
- Create: `D:\MTI_LOCAL` from `D:\MTI`
- Modify: `.gitignore`
- Create: `data/.gitkeep`, `secrets/.gitkeep`, `.env.example`, `README_LOCAL.md`

**Interfaces:**
- Consumes: the tracked source at `D:\MTI` and the three profile directories below `config/profiles`.
- Produces: an independent repository with no remotes and documented, ignored local-only state locations.

- [ ] **Step 1: Create a clone rather than a worktree and remove every remote**

Run from PowerShell:

```powershell
git clone --no-local D:\MTI D:\MTI_LOCAL
git -C D:\MTI_LOCAL remote remove origin
git -C D:\MTI_LOCAL remote -v
```

Expected: the last command has no output; `D:\MTI_LOCAL\.git` exists and no production remote is configured.

- [ ] **Step 2: Add the failing layout/readiness test**

Create `tests/test_local_runtime.py` with the first test contract:

```python
from pathlib import Path

from mbi.local_runtime import LocalLayout


def test_layout_uses_only_root_data_paths(tmp_path: Path) -> None:
    layout = LocalLayout.from_root(tmp_path)

    assert layout.data_root == tmp_path / "data"
    assert layout.profile_state_path("mti") == tmp_path / "data" / "mti" / "mti-state.sqlite"
    assert layout.profile_state_path("sni") == tmp_path / "data" / "sni" / "sni-state.sqlite"
    assert layout.profile_state_path("x-mti-news") == tmp_path / "data" / "x-mti-news" / "state.sqlite"
```

- [ ] **Step 3: Run the test to verify the missing runtime helper fails**

Run:

```powershell
uv run pytest tests/test_local_runtime.py::test_layout_uses_only_root_data_paths -v
```

Expected: FAIL because `mbi.local_runtime` does not exist.

- [ ] **Step 4: Create the ignored state skeleton and the local environment template**

Update `.gitignore` with these exact entries while retaining existing rules:

```gitignore
# Windows MBI_local runtime state (never synchronize or commit)
data/**
!data/.gitkeep
secrets/**
!secrets/.gitkeep
```

Create `.env.example` with names only, never values:

```dotenv
MTI_API_ID=
MTI_API_HASH=
MTI_BOT_TOKEN=
MTI_DESTINATION_CHAT=
MTI_SOURCE_CHANNEL=
SNI_SOURCE_CHANNEL=
SNI_DESTINATION_CHAT=
X_MTI_NEWS_SOURCE_CHANNEL=
X_MTI_NEWS_DESTINATION_CHAT=
MTI_CODEX_BIN=codex
```

Create `data/.gitkeep` and `secrets/.gitkeep`. Do not create `.env`.

- [ ] **Step 5: Add the initial operator guide**

Create `README_LOCAL.md` containing these exact operational constraints and commands:

```markdown
# MBI_local (Windows)

This repository is a manual fallback and development runtime. It has no production remote and never synchronizes state automatically.

## Initial setup

1. Copy `.env.example` to `.env` and set the local Telegram/Codex values.
2. Prepare the six files described in `Setup-Local.ps1 -Help` from a production snapshot.
3. Run `powershell -ExecutionPolicy Bypass -File .\Setup-Local.ps1 -Snapshot D:\MBI_SNAPSHOT`.
4. Run `uv run start.py`, then open <http://127.0.0.1:8501>.

## Operating rules

- Use Operations to run a profile manually. Telegram delivery remains enabled.
- Never copy `data`, `secrets`, `.env`, reports, or `.git` from `D:\MTI` using the update script.
- Before `Update-From-MTI.ps1`, commit or discard local source experiments. The script refuses a dirty local repository.
```

- [ ] **Step 6: Commit the local-repository scaffold**

Run:

```powershell
git add .gitignore .env.example data/.gitkeep secrets/.gitkeep README_LOCAL.md tests/test_local_runtime.py
git commit -m "feat(local): add independent Windows runtime scaffold"
```

## Task 2: Implement local layout, configuration, and loopback startup

**Files:**
- Create: `mbi/local_runtime.py`, `start.py`
- Modify: `config/profiles/mti/runtime.toml`, `config/profiles/sni/runtime.toml`, `config/profiles/x-mti-news/runtime.toml`, `config/profiles/x-mti-news/providers.toml`
- Modify: `tests/test_local_runtime.py`

**Interfaces:**
- Consumes: `LocalLayout.from_root(root: Path) -> LocalLayout` from Task 1's test contract and `.env` in repository root.
- Produces: `prepare_local_environment(root: Path, environ: MutableMapping[str, str]) -> LocalLayout` and `check_local_readiness(layout: LocalLayout, environ: Mapping[str, str]) -> list[str]`; `start.py` exits non-zero with the joined readiness errors or invokes Uvicorn on loopback.

- [ ] **Step 1: Extend the failing test with environment and missing-artifact contracts**

Append to `tests/test_local_runtime.py`:

```python
import os

from mbi.local_runtime import check_local_readiness, prepare_local_environment


def test_prepare_environment_sets_local_roots_before_app_import(tmp_path: Path) -> None:
    (tmp_path / "config" / "profiles").mkdir(parents=True)
    environ: dict[str, str] = {}

    layout = prepare_local_environment(tmp_path, environ)

    assert environ["MBI_LOCAL_WINDOWS"] == "1"
    assert environ["MBI_LOCAL_ROOT"] == str(tmp_path)
    assert environ["MBI_CONFIG_ROOT"] == str(tmp_path / "config" / "profiles")
    assert environ["MBI_CONFIG_SOURCE"] == str(tmp_path)
    assert environ["MBI_ADMIN_STATE_DIR"] == str(tmp_path / "data" / "admin")
    assert layout.job_store == tmp_path / "data" / "admin" / "jobs.sqlite"


def test_readiness_names_every_missing_profile_artifact(tmp_path: Path) -> None:
    layout = LocalLayout.from_root(tmp_path)

    errors = check_local_readiness(layout, {"MTI_CODEX_BIN": "codex"})

    assert any("mti" in error and "mti-state.sqlite" in error for error in errors)
    assert any("sni" in error and "telegram.session" in error for error in errors)
    assert any("x-mti-news" in error and "state.sqlite" in error for error in errors)
```

- [ ] **Step 2: Run the focused test file and verify it fails**

Run:

```powershell
uv run pytest tests/test_local_runtime.py -v
```

Expected: FAIL because the helper functions are absent.

- [ ] **Step 3: Implement the minimal stdlib local runtime module**

Create `mbi/local_runtime.py`. Define exactly:

```python
LOCAL_PROFILES = ("mti", "sni", "x-mti-news")


@dataclass(frozen=True, slots=True)
class LocalLayout:
    root: Path
    data_root: Path
    job_store: Path

    @classmethod
    def from_root(cls, root: Path) -> "LocalLayout": ...
    def profile_root(self, profile_id: str) -> Path: ...
    def profile_state_path(self, profile_id: str) -> Path: ...
    def profile_session_path(self, profile_id: str) -> Path: ...


def load_dotenv(path: Path, environ: MutableMapping[str, str]) -> None: ...
def prepare_local_environment(root: Path, environ: MutableMapping[str, str]) -> LocalLayout: ...
def check_local_readiness(layout: LocalLayout, environ: Mapping[str, str]) -> list[str]: ...
```

Implementation rules:

- Resolve `root`; require `root / "start.py"`, `root / "config" / "profiles"`, and `root.name == "MTI_LOCAL"`. Raise `RuntimeError` otherwise.
- Parse only `KEY=VALUE` `.env` lines, ignore blank/comment lines, and use `environ.setdefault(key, value)` so an explicit process variable wins.
- Create `data/admin` and each profile `work`, `reports`, `locks` directory before readiness checks.
- Set `MBI_CONFIG_ROOT`, `MBI_CONFIG_SOURCE`, `MBI_LOCAL_ROOT`, `MBI_LOCAL_WINDOWS`, `MBI_LOCAL_MANUAL_ONLY`, `MBI_ADMIN_STATE_DIR`, and `MBI_JOB_STORE` before the API module is imported.
- Require `.env`, all three profile directories, each profile state/session path, and the configured `MTI_CODEX_BIN` executable only when it is an absolute/relative path. Do not call `codex login` here; missing login must not prevent Console startup.

- [ ] **Step 4: Create the single entrypoint**

Create `start.py`:

```python
from __future__ import annotations

import os
import sys
from pathlib import Path

from mbi.local_runtime import check_local_readiness, prepare_local_environment


def main() -> int:
    root = Path(__file__).resolve().parent
    layout = prepare_local_environment(root, os.environ)
    errors = check_local_readiness(layout, os.environ)
    if errors:
        print("MBI_local is not ready:\n- " + "\n- ".join(errors), file=sys.stderr)
        return 2
    import uvicorn
    uvicorn.run("mbi_api.app:app", host="127.0.0.1", port=8501)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Repoint all local profile runtime files**

In each `config/profiles/<profile>/runtime.toml`, replace Linux state/work/report/lock paths with the exact Windows-local paths below:

```toml
# mti
state_path = "D:/MTI_LOCAL/data/mti/mti-state.sqlite"
work_dir = "D:/MTI_LOCAL/data/mti/work"
report_dir = "D:/MTI_LOCAL/data/mti/reports"
lock_dir = "D:/MTI_LOCAL/data/mti/locks"

# sni
state_path = "D:/MTI_LOCAL/data/sni/sni-state.sqlite"
work_dir = "D:/MTI_LOCAL/data/sni/work"
report_dir = "D:/MTI_LOCAL/data/sni/reports"
lock_dir = "D:/MTI_LOCAL/data/sni/locks"

# x-mti-news
state_path = "D:/MTI_LOCAL/data/x-mti-news/state.sqlite"
work_dir = "D:/MTI_LOCAL/data/x-mti-news/work"
report_dir = "D:/MTI_LOCAL/data/x-mti-news/reports"
lock_dir = "D:/MTI_LOCAL/data/x-mti-news/locks"
```

In `config/profiles/x-mti-news/providers.toml`, replace the hard-coded `/var/lib/x-mti-news/telegram.session` and source channel with:

```toml
session = "${X_MTI_NEWS_SOURCE_SESSION}"
source_channel = "${X_MTI_NEWS_SOURCE_CHANNEL}"
```

Set `X_MTI_NEWS_SOURCE_SESSION=D:/MTI_LOCAL/data/x-mti-news/telegram.session` in `.env.example`; set the other two session variables to their matching `D:/MTI_LOCAL/data/<profile>/telegram.session` paths too.

- [ ] **Step 6: Run local runtime tests and configuration validation**

Run:

```powershell
uv run pytest tests/test_local_runtime.py -v
uv run python -c "from pathlib import Path; import tomllib; [tomllib.loads(path.read_text(encoding='utf-8')) for path in Path('config/profiles').glob('*/runtime.toml')]; print('runtime TOML: OK')"
```

Expected: tests PASS and `runtime TOML: OK`.

- [ ] **Step 7: Commit startup and local path isolation**

Run:

```powershell
git add start.py mbi/local_runtime.py config/profiles .env.example tests/test_local_runtime.py
git commit -m "feat(local): add loopback Windows entrypoint"
```

## Task 3: Add safe, offline snapshot seeding

**Files:**
- Create: `scripts/setup_local_snapshot.py`, `Setup-Local.ps1`, `tests/test_local_snapshot.py`
- Modify: `README_LOCAL.md`

**Interfaces:**
- Consumes: a canonical snapshot root containing `mti/mti-state.sqlite`, `mti/telegram.session`, `sni/sni-state.sqlite`, `sni/telegram.session`, `x-mti-news/state.sqlite`, and `x-mti-news/telegram.session`.
- Produces: `seed_snapshot(snapshot_root: Path, layout: LocalLayout, *, replace: bool) -> None`; it copies only validated files into the six paths returned by `LocalLayout`.

- [ ] **Step 1: Write the failing snapshot tests**

Create `tests/test_local_snapshot.py`:

```python
import sqlite3
from pathlib import Path

import pytest

from mbi.local_runtime import LocalLayout
from scripts.setup_local_snapshot import SnapshotError, seed_snapshot


def _sqlite(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("create table checkpoint (id integer)")


def _snapshot(root: Path) -> Path:
    for profile, state_name in (("mti", "mti-state.sqlite"), ("sni", "sni-state.sqlite"), ("x-mti-news", "state.sqlite")):
        _sqlite(root / profile / state_name)
        (root / profile / "telegram.session").write_bytes(b"telegram-session")
    return root


def test_seed_snapshot_maps_all_three_profiles(tmp_path: Path) -> None:
    layout = LocalLayout.from_root(tmp_path / "MTI_LOCAL")
    layout.root.mkdir()

    seed_snapshot(_snapshot(tmp_path / "snapshot"), layout, replace=False)

    assert layout.profile_state_path("mti").exists()
    assert layout.profile_state_path("sni").exists()
    assert layout.profile_state_path("x-mti-news").exists()
    assert layout.profile_session_path("mti").read_bytes() == b"telegram-session"


def test_seed_snapshot_refuses_existing_state_without_explicit_restore(tmp_path: Path) -> None:
    layout = LocalLayout.from_root(tmp_path / "MTI_LOCAL")
    layout.root.mkdir()
    layout.profile_state_path("mti").parent.mkdir(parents=True)
    layout.profile_state_path("mti").write_bytes(b"existing")

    with pytest.raises(SnapshotError, match="mti-state.sqlite"):
        seed_snapshot(_snapshot(tmp_path / "snapshot"), layout, replace=False)
```

- [ ] **Step 2: Run the snapshot tests and verify they fail**

Run:

```powershell
uv run pytest tests/test_local_snapshot.py -v
```

Expected: FAIL because `scripts.setup_local_snapshot` does not exist.

- [ ] **Step 3: Implement strict snapshot validation and copy**

Create `scripts/setup_local_snapshot.py` using only `argparse`, `shutil`, `sqlite3`, and `pathlib`. Define:

```python
class SnapshotError(RuntimeError):
    pass


def seed_snapshot(snapshot_root: Path, layout: LocalLayout, *, replace: bool) -> None:
    ...
```

For each profile, require both a regular session file and a regular SQLite file. Open SQLite read-only before any destination copy:

```python
connection = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
try:
    connection.execute("select name from sqlite_master limit 1").fetchone()
finally:
    connection.close()
```

Validate all six inputs before creating or replacing any destination. If any destination state/session exists and `replace` is false, raise `SnapshotError` naming that exact destination. With `replace=True`, copy with `shutil.copy2`; do not delete parent directories or any unrelated local file. The CLI accepts `--snapshot <path>` and `--replace`, creates `LocalLayout` from the repository root, and prints `snapshot seeded: mti, sni, x-mti-news` only after all copies succeed.

- [ ] **Step 4: Add the PowerShell wrapper and document the canonical snapshot**

Create `Setup-Local.ps1`:

```powershell
param(
  [Parameter(Mandatory = $true)][string]$Snapshot,
  [switch]$Replace
)
$root = Split-Path -Parent $PSCommandPath
$arguments = @("scripts/setup_local_snapshot.py", "--snapshot", $Snapshot)
if ($Replace) { $arguments += "--replace" }
Push-Location $root
try { uv run python @arguments } finally { Pop-Location }
```

Append this exact required snapshot tree to `README_LOCAL.md`:

```text
D:\MBI_SNAPSHOT\
  mti\mti-state.sqlite
  mti\telegram.session
  sni\sni-state.sqlite
  sni\telegram.session
  x-mti-news\state.sqlite
  x-mti-news\telegram.session
```

- [ ] **Step 5: Run snapshot tests and PowerShell help**

Run:

```powershell
uv run pytest tests/test_local_snapshot.py -v
powershell -ExecutionPolicy Bypass -File .\Setup-Local.ps1 -?
```

Expected: snapshot tests PASS; PowerShell prints the two parameters and does not contact a server.

- [ ] **Step 6: Commit offline snapshot setup**

Run:

```powershell
git add scripts/setup_local_snapshot.py Setup-Local.ps1 tests/test_local_snapshot.py README_LOCAL.md
git commit -m "feat(local): seed isolated profile snapshots"
```

## Task 4: Permit analyzer artifacts only in explicit Windows-local mode

**Files:**
- Modify: `mbi/adapters/analysis/codex.py`, `mbi/adapters/analysis/opencode.py`
- Modify: `tests/test_codex.py`, `tests/test_opencode.py`

**Interfaces:**
- Consumes: `MBI_LOCAL_WINDOWS`, `MBI_LOCAL_ROOT`, and an artifact `Path` supplied by existing analyzer invocation.
- Produces: `is_windows_local_artifact(artifacts: Path, environ: Mapping[str, str], platform: str) -> bool` in a shared minimal helper module `mbi/local_runtime.py`; both analyzers use it before applying POSIX chmod.

- [ ] **Step 1: Add failing Codex guard regression tests**

Add these tests to `tests/test_codex.py`, using the existing analyzer fixture/fake command executor pattern in that file:

```python
def test_codex_rejects_windows_without_explicit_local_mode(tmp_path, monkeypatch):
    monkeypatch.delenv("MBI_LOCAL_WINDOWS", raising=False)
    monkeypatch.delenv("MBI_LOCAL_ROOT", raising=False)
    analyzer = _codex_analyzer(tmp_path, platform="nt")

    with pytest.raises(AnalysisError, match="requires POSIX permission enforcement"):
        asyncio.run(analyzer._run("prompt", tmp_path / "outside"))


def test_codex_allows_windows_local_artifacts_only_under_data_root(tmp_path, monkeypatch):
    root = tmp_path / "MTI_LOCAL"
    artifacts = root / "data" / "mti" / "work" / "run"
    monkeypatch.setenv("MBI_LOCAL_WINDOWS", "1")
    monkeypatch.setenv("MBI_LOCAL_ROOT", str(root))
    analyzer = _codex_analyzer(tmp_path, platform="nt")

    asyncio.run(analyzer._run("prompt", artifacts))

    with pytest.raises(AnalysisError, match="requires POSIX permission enforcement"):
        asyncio.run(analyzer._run("prompt", root / "reports" / "run"))
```

Adapt the last assertion to the existing fake runner's successful response object; do not introduce a real Codex subprocess.

- [ ] **Step 2: Add the equivalent failing OpenCode tests**

Add equivalent tests to `tests/test_opencode.py`, using that file's existing fake command executor. The assertions and environment values must be identical except for the analyzer helper name.

- [ ] **Step 3: Run the two focused test files and verify the new local case fails**

Run:

```powershell
uv run pytest tests/test_codex.py tests/test_opencode.py -v
```

Expected: the newly added Windows-local tests FAIL because both adapters reject all `nt` platforms.

- [ ] **Step 4: Implement one shared narrow predicate and use it in both adapters**

Add this function to `mbi/local_runtime.py`:

```python
def is_windows_local_artifact(
    artifacts: Path, environ: Mapping[str, str], platform: str,
) -> bool:
    if platform != "nt" or environ.get("MBI_LOCAL_WINDOWS") != "1":
        return False
    configured_root = environ.get("MBI_LOCAL_ROOT")
    if not configured_root:
        return False
    try:
        artifacts.resolve().relative_to(Path(configured_root).resolve() / "data")
    except ValueError:
        return False
    return True
```

In each analyzer, replace the unconditional Windows rejection with:

```python
is_local_windows = is_windows_local_artifact(artifacts, os.environ, self._platform)
if self._platform == "nt" and not is_local_windows:
    raise AnalysisError("Codex runner requires POSIX permission enforcement")
```

For Codex, skip the existing `_restrict(...)` calls only when `is_local_windows` is true. Do the same in OpenCode. Retain every existing directory creation, prompt, sandbox, execution and validation path. Do not change the error class or non-Windows chmod mode.

- [ ] **Step 5: Run focused and full adapter tests**

Run:

```powershell
uv run pytest tests/test_codex.py tests/test_opencode.py -v
uv run pytest tests/test_local_runtime.py tests/test_codex.py tests/test_opencode.py -v
```

Expected: PASS. The normal Windows rejection and all POSIX permission tests remain green.

- [ ] **Step 6: Commit the conditional analyzer guard**

Run:

```powershell
git add mbi/local_runtime.py mbi/adapters/analysis/codex.py mbi/adapters/analysis/opencode.py tests/test_codex.py tests/test_opencode.py
git commit -m "feat(local): allow guarded Windows analyzer artifacts"
```

## Task 5: Make Console operations accurately manual-only

**Files:**
- Modify: `ui/_lib/operations.py`, `mbi_api/routes/profiles.py`
- Modify: `tests/test_operations.py`, `tests/test_profile_routes.py`

**Interfaces:**
- Consumes: `MBI_LOCAL_MANUAL_ONLY=1` set by `prepare_local_environment`.
- Produces: `available_operations()` returns only CLI-based safe operations in local mode; profile status API reports `Manual-only` without querying systemd.

- [ ] **Step 1: Locate the existing operation-list and runtime-status tests before changing code**

Run:

```powershell
rg -n "OPERATION_REGISTRY|OperationExecutor|list.*operation|systemctl|runtime.*state|profile.*status" ui/_lib/operations.py mbi_api/routes/profiles.py tests
```

Expected: identify the exact public functions already used by the routes. Reuse them; do not add a second registry or route.

- [ ] **Step 2: Add failing local-operation tests beside the existing public API tests**

Use the function names discovered in Step 1. The test assertions must have this behavior:

```python
def test_local_mode_exposes_only_cli_operations(monkeypatch):
    monkeypatch.setenv("MBI_LOCAL_MANUAL_ONLY", "1")
    specs = available_operations()

    assert {spec.key for spec in specs} >= {"status", "validate", "run-dry", "run", "bootstrap", "probe-delivery"}
    assert all(spec.executor is OperationExecutor.CLI for spec in specs)


def test_local_profile_status_is_manual_without_systemctl(monkeypatch):
    monkeypatch.setenv("MBI_LOCAL_MANUAL_ONLY", "1")

    status = profile_runtime_state("sni")

    assert status.label == "Manual-only"
```

If the existing status return type is a dict, assert its existing `status`/`detail` keys rather than inventing `label`.

- [ ] **Step 3: Run the focused tests and verify local mode currently fails**

Run the exact two test node IDs added in Step 2.

Expected: FAIL because script operations are still included and the route tries to inspect systemd.

- [ ] **Step 4: Implement local-mode behavior at the existing shared boundary**

Add one function at the existing registry boundary:

```python
def available_operations() -> tuple[OperationSpec, ...]:
    if os.environ.get("MBI_LOCAL_MANUAL_ONLY") == "1":
        return tuple(spec for spec in OPERATION_REGISTRY if spec.executor is OperationExecutor.CLI)
    return OPERATION_REGISTRY
```

Replace direct route/UI iteration over `OPERATION_REGISTRY` with `available_operations()`. In the existing profile runtime-state helper, return the already-supported inactive/manual status payload immediately when `MBI_LOCAL_MANUAL_ONLY == "1"`; do not invoke `systemctl`, deployment scripts or scheduler inspection. Keep non-local behavior byte-for-byte equivalent.

- [ ] **Step 5: Run operation and route regressions**

Run:

```powershell
uv run pytest tests/test_operations.py tests/test_profile_routes.py -v
```

Expected: PASS, including prior Linux/default-mode tests.

- [ ] **Step 6: Commit manual-only Console behavior**

Run:

```powershell
git add ui/_lib/operations.py mbi_api/routes/profiles.py tests/test_operations.py tests/test_profile_routes.py
git commit -m "feat(local): keep Console operations manual-only"
```

## Task 6: Add source-only update with protected paths

**Files:**
- Create: `scripts/update_local_source.py`, `Update-From-MTI.ps1`, `tests/test_local_source_update.py`
- Modify: `README_LOCAL.md`

**Interfaces:**
- Consumes: `sync_local_source(source: Path, destination: Path) -> list[Path]` and a clean destination Git worktree.
- Produces: an opt-in, one-way copy of selected source/config paths while refusing protected locations and a dirty destination worktree.

- [ ] **Step 1: Write failing protected-path and dirty-repository tests**

Create `tests/test_local_source_update.py`:

```python
from pathlib import Path

import pytest

from scripts.update_local_source import LocalUpdateError, sync_local_source


def test_source_update_copies_code_but_never_protected_local_state(tmp_path: Path) -> None:
    source, destination = tmp_path / "source", tmp_path / "destination"
    (source / "mbi").mkdir(parents=True)
    (source / "mbi" / "marker.py").write_text("MARKER = 1\n")
    (source / "data").mkdir()
    (source / "data" / "secret.sqlite").write_text("do-not-copy")
    (destination / "data").mkdir(parents=True)
    (destination / "data" / "state.sqlite").write_text("keep")
    (destination / ".git").mkdir()

    sync_local_source(source, destination, is_dirty=lambda _: False)

    assert (destination / "mbi" / "marker.py").read_text() == "MARKER = 1\n"
    assert (destination / "data" / "state.sqlite").read_text() == "keep"
    assert not (destination / "data" / "secret.sqlite").exists()


def test_source_update_refuses_dirty_destination(tmp_path: Path) -> None:
    with pytest.raises(LocalUpdateError, match="dirty"):
        sync_local_source(tmp_path / "source", tmp_path / "destination", is_dirty=lambda _: True)
```

- [ ] **Step 2: Run the test file to verify it fails**

Run:

```powershell
uv run pytest tests/test_local_source_update.py -v
```

Expected: FAIL because `scripts.update_local_source` does not exist.

- [ ] **Step 3: Implement a deliberately small selected-path copier**

Create `scripts/update_local_source.py` with:

```python
PROTECTED = frozenset({"data", "secrets", ".env", ".git", ".venv", "reports"})
SYNC_ITEMS = ("mbi", "mbi_api", "ui", "config", "scripts", "tests", "pyproject.toml", "uv.lock", "README.md")

class LocalUpdateError(RuntimeError):
    pass

def sync_local_source(source: Path, destination: Path, *, is_dirty: Callable[[Path], bool]) -> list[Path]: ...
```

Rules:

- Resolve both roots and refuse equality, absent source, absent destination, missing destination `.git`, or `is_dirty(destination)`.
- Copy only entries in `SYNC_ITEMS` that exist in `source`; never use a mirror/delete mode.
- Before copying each item, reject it if its first path component is in `PROTECTED`.
- Use `shutil.copy2` for files and `shutil.copytree(..., dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))` for directories.
- CLI accepts `--source` and `--destination`; its dirty check runs `git -C <destination> status --porcelain` with `subprocess.run(check=True, capture_output=True, text=True)`.

- [ ] **Step 4: Add the PowerShell wrapper and source-update documentation**

Create `Update-From-MTI.ps1`:

```powershell
param([string]$Source = "D:\MTI")
$root = Split-Path -Parent $PSCommandPath
Push-Location $root
try { uv run python scripts/update_local_source.py --source $Source --destination $root } finally { Pop-Location }
```

Append to `README_LOCAL.md`:

```markdown
## Updating local source

Commit or discard local source changes first, then run `powershell -ExecutionPolicy Bypass -File .\Update-From-MTI.ps1`. It copies source/config only. It never deletes files and never copies `data`, `secrets`, `.env`, `.git`, reports, or `.venv`.
```

- [ ] **Step 5: Run update tests and a no-op protected-path check**

Run:

```powershell
uv run pytest tests/test_local_source_update.py -v
git status --short
```

Expected: tests PASS; confirm `data/`, `secrets/`, and `.env` are not staged.

- [ ] **Step 6: Commit source-update safety**

Run:

```powershell
git add scripts/update_local_source.py Update-From-MTI.ps1 tests/test_local_source_update.py README_LOCAL.md
git commit -m "feat(local): add protected source update"
```

## Task 7: Verify the complete local bundle without production access

**Files:**
- Modify: `tests/test_local_runtime.py`, `README_LOCAL.md`

**Interfaces:**
- Consumes: setup, startup, analyzer and local-mode APIs from Tasks 2–6.
- Produces: reproducible operator smoke procedure proving all three profiles load from `D:\MTI_LOCAL\data` and Console binds only loopback.

- [ ] **Step 1: Add a startup command-construction test**

Refactor `start.py` minimally so it exposes this pure helper:

```python
def server_options() -> dict[str, object]:
    return {"host": "127.0.0.1", "port": 8501}
```

Add to `tests/test_local_runtime.py`:

```python
from start import server_options


def test_local_server_is_loopback_only() -> None:
    assert server_options() == {"host": "127.0.0.1", "port": 8501}
```

- [ ] **Step 2: Run the test to verify it fails, then add the minimal helper**

Run:

```powershell
uv run pytest tests/test_local_runtime.py::test_local_server_is_loopback_only -v
```

Expected before implementation: FAIL because `server_options` is absent. After adding it, pass `**server_options()` to `uvicorn.run` and rerun the same command; expected PASS.

- [ ] **Step 3: Run the complete fast test set**

Run:

```powershell
uv run pytest tests/test_local_runtime.py tests/test_local_snapshot.py tests/test_local_source_update.py tests/test_codex.py tests/test_opencode.py tests/test_operations.py tests/test_profile_routes.py -v
```

Expected: PASS.

- [ ] **Step 4: Perform the one-time operator smoke check with a real prepared snapshot**

Run:

```powershell
powershell -ExecutionPolicy Bypass -File .\Setup-Local.ps1 -Snapshot D:\MBI_SNAPSHOT
uv run start.py
```

In a second PowerShell window:

```powershell
Invoke-RestMethod http://127.0.0.1:8501/api/profiles
Get-NetTCPConnection -LocalPort 8501 | Select-Object LocalAddress, State
```

Expected: the API includes `mti`, `sni`, and `x-mti-news`; listener address is `127.0.0.1`. In Console, open Operations and run one `run-dry` for each profile. Confirm generated work/report paths begin with `D:\MTI_LOCAL\data\` and `git -C D:\MTI status --short` remains unchanged.

- [ ] **Step 5: Record the recovery procedure and commit final local code**

Append to `README_LOCAL.md`:

```markdown
## Recovery use

When production is unavailable, start this Console and run `run-dry` for the profile first. If the result is correct, run `run`; its publisher sends Telegram using the local `.env`. Local and production checkpoints do not reconcile automatically when production returns.
```

Run:

```powershell
git add start.py tests/test_local_runtime.py README_LOCAL.md
git commit -m "test(local): verify loopback fallback runtime"
git status --short
```

Expected: no tracked changes. Do not add or commit `.env`, `data/`, `secrets/`, report artifacts, or snapshot files.

## Self-Review

- **Spec coverage:** Tasks 1–2 implement standalone root, three profiles, path isolation, `.env`, loopback startup and manual entrypoint. Task 3 implements offline initial checkpoint/session snapshot. Task 4 preserves production enforcement while allowing only bounded Windows-local analyzer execution. Task 5 makes Console manual-only and persistent job storage local. Task 6 implements the opt-in, protected one-way source update. Task 7 verifies loopback API, all profiles, manual runs and no writes to `D:\MTI`.
- **Placeholder scan:** No `TBD`, `TODO`, "similar to", or unspecified test step remains. The two test adaptation notes explicitly direct reuse of existing fake executors/return types rather than creating competing test infrastructure.
- **Type consistency:** `LocalLayout`, `prepare_local_environment`, `check_local_readiness`, `seed_snapshot`, `sync_local_source`, and `is_windows_local_artifact` are defined before later tasks consume them. Paths use `pathlib.Path`; environment inputs use mapping types.
- **Review focus:** Task 3 covers incomplete/existing snapshot state; Task 4 covers spoofed/outside Windows artifacts; Task 6 covers dirty/protected source updates; Task 5 covers manual operations/status; Task 2 covers deterministic missing-artifact errors without login dependency.
