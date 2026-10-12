# Profile Workspace Parity Implementation Plan

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Khôi phục đầy đủ năng lực quản trị profile của UI Streamlit cũ trên React Admin Console hiện tại, theo kiến trúc profile-first, transaction-based và provider-neutral.

**Architecture:** Giữ `config/profiles/{profile_id}/` làm nguồn chân lý. React Profile Workspace điều phối các API profile, config, prompt, rules, incidents và operations hiện có; mọi mutation đi qua validation, Git transaction và audit. Config save và deployment sync là hai bước độc lập.

**Tech Stack:** Python 3, Starlette, TOML, SQLite operational stores, Git transaction engine, React, TypeScript, Vite, Tailwind CSS, pytest.

**Spec:** `docs/superpowers/specs/2026-09-07-profile-workspace-parity-design.md`

## Global Constraints

- `config/profiles/{profile_id}/` là nguồn chân lý cấu hình.
- Không hard-code MTI/SNI trong luồng profile CRUD, rules, prompt hoặc operations.
- Secret chỉ được sửa qua SSH; API/UI chỉ hiển thị `configured` hoặc `missing`.
- Validate trước side effect; mọi mutation cấu hình phải có Git commit và audit event.
- Phân biệt `config`, `runtime` và `deployment` state.
- Save cấu hình không tự động activate runtime; Sync là thao tác explicit.
- Không xoá database, checkpoint, reports, logs, work hoặc lock khi xoá profile.
- Không thêm state manager frontend, component library hoặc database quản trị mới.
- Không nhận shell command tùy ý từ UI.
- Không thay đổi analyzer interface hoặc pipeline nghiệp vụ ngoài phần cần profile scope.
- Mỗi task phải có focused verification trước khi commit.

## File Map

Backend hiện có và trách nhiệm sau thay đổi:

- `mbi_api/routes/profiles.py`: profile read model, lifecycle API, preflight/delete response.
- `mbi_api/profile_transactions.py`: bundle transaction, backup, stop/disable và Git commit.
- `mbi_api/routes/config.py`: profile config/prompt read-write, không còn default profile implicit.
- `mbi_api/routes/rules.py`: rules CRUD và catalog operations theo profile.
- `mbi_api/routes/incidents.py`: incident read model theo profile.
- `mbi_api/routes/operations.py`: operation allowlist, profile job status/history.
- `mbi_api/job_store.py`: persistent operation jobs theo profile.
- `ui/_lib/profiles_manager.py`: profile metrics và checkpoint read helpers.

Frontend hiện có và trách nhiệm sau thay đổi:

- `ui/frontend/src/pages/ProfilesPage.tsx`: profile registry và workspace shell.
- `ui/frontend/src/pages/ConfigPage.tsx`: config/prompt/secrets editor dùng profile đang chọn.
- `ui/frontend/src/pages/RulesPage.tsx`: rules/catalog editor dùng profile đang chọn.
- `ui/frontend/src/pages/IncidentsPage.tsx`: incidents dùng profile đang chọn.
- `ui/frontend/src/pages/OperationsPage.tsx`: operations/jobs dùng profile đang chọn.
- `ui/frontend/src/api.ts`: typed API methods.
- `ui/frontend/src/types.ts`: shared contracts.
- `ui/frontend/src/App.tsx`: active profile và navigation.

Tests:

- `tests/api/test_mbi_api.py`: route contract and HTTP behavior.
- `tests/api/test_profile_transactions.py`: bundle transaction/lifecycle safety.
- `tests/ui/test_profiles_manager.py`: metrics/checkpoint helpers.
- `tests/ui/test_operations.py`: operation allowlist/profile scoping.
- `tests/ui/test_incident_feed_and_rules.py`: rules and incident read behavior.
- `ui/frontend/`: Vite type/build verification; no new frontend test framework.

---

### Task 1: Chuẩn hóa profile read model và trạng thái workspace

**Files:**
- Modify: `mbi_api/routes/profiles.py`
- Modify: `ui/_lib/profiles_manager.py`
- Modify: `ui/frontend/src/types.ts`
- Modify: `tests/api/test_mbi_api.py`
- Modify: `tests/ui/test_profiles_manager.py`

**Interfaces:**
- Produces `Profile` payload fields: `id`, `name`, `domain`, `description`, `enabled`, `config_state`, `runtime_state`, `deployment_state`, `mode`, `schedule`, `analyzer`, `metrics`, `commit`, `bundle_hash`.
- Produces metric fields: `effective_source_channel`, `effective_destination_chat`, `checkpoint`, `checkpoint_time`, `rules_count`, `enabled_rules`, `critical_rules`, `high_rules`, `catalogs_count`, prompt/config existence.
- Keeps `GET /api/profiles`, `GET /api/profiles/{id}` and `GET /api/profiles/{id}/status` backward-compatible for existing consumers.

- [ ] **Step 1: Add failing API contract assertions**

Add tests that call the profile list/detail/status handlers with a temporary profile directory and assert the three state fields and profile-scoped metrics are present:

```python
assert profile["config_state"] in {"enabled", "disabled"}
assert profile["runtime_state"] in {"active", "inactive", "failed", "unknown"}
assert profile["deployment_state"] in {"applied", "pending", "failed", "unknown"}
assert profile["metrics"]["checkpoint"] in {"Chưa có", "#68000"}
```

Run: `pytest tests/api/test_mbi_api.py -k profile -q`

Expected: FAIL because the current response does not expose the complete workspace read model.

- [ ] **Step 2: Extend the backend read model**

Read profile runtime/config data through existing discovery and metrics helpers. Add mode/schedule/analyzer fields by reading the profile bundle, and keep unavailable runtime information as `unknown` rather than inferring `active`.

- [ ] **Step 3: Remove profile-specific fallback guesses from metrics**

Keep environment resolution and checkpoint compatibility paths, but make the selected profile ID explicit in every lookup. Do not add new MTI/SNI branches; use profile bundle paths and `resolve_profile_database`.

- [ ] **Step 4: Align TypeScript contracts**

Update `Profile`, `ProfileMetrics`, `ProfileRuntimeStatus` and related types so optional fields represent genuinely unavailable values and do not use `any` for profile state.

- [ ] **Step 5: Run focused verification**

Run: `pytest tests/api/test_mbi_api.py -k profile -q` and `pytest tests/ui/test_profiles_manager.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add mbi_api/routes/profiles.py ui/_lib/profiles_manager.py ui/frontend/src/types.ts tests/api/test_mbi_api.py tests/ui/test_profiles_manager.py
git commit -m "feat: expose complete profile workspace read model"
```

### Task 2: Hoàn thiện config/prompt profile scope và transaction response

**Files:**
- Modify: `mbi_api/routes/config.py`
- Modify: `mbi_api/profile_transactions.py`
- Modify: `ui/frontend/src/api.ts`
- Modify: `ui/frontend/src/pages/ConfigPage.tsx`
- Modify: `tests/api/test_mbi_api.py`
- Modify: `tests/api/test_profile_transactions.py`

**Interfaces:**
- `GET/PUT /api/profiles/{profile_id}/config` remains the canonical config editor contract.
- `GET/PUT /api/profiles/{profile_id}/prompts` remains the canonical prompt editor contract.
- Every mutation response includes `profile_id`, `commit`, `bundle_hash`, `deployment_state`.
- Legacy query-based config endpoints either require `profile_id` or delegate to the path-based profile endpoint; no implicit default is allowed.

- [ ] **Step 1: Add failing tests for missing profile scope**

```python
def test_config_query_endpoint_requires_profile_id(client):
    response = client.get("/api/config/files")
    assert response.status_code == 400

def test_prompt_update_returns_commit_and_pending_state(client, profile_id):
    response = client.put(f"/api/profiles/{profile_id}/prompts", json={"name": "extract.md", "content": "safe"})
    assert response.json()["profile_id"] == profile_id
    assert response.json()["deployment_state"] == "pending"
```

Run: `pytest tests/api/test_mbi_api.py -k 'config or prompt' -q`

Expected: FAIL where implicit `mti` fallback or incomplete mutation response remains.

- [ ] **Step 2: Make all config reads/writes profile explicit**

Change `list_config_files`, `get_config_file` and `update_config_file` to require a normalized profile ID. Reuse the existing transaction allowlist and reject paths outside the selected profile bundle.

- [ ] **Step 3: Add prompt validation and transaction metadata**

Keep safe text validation, but return the same commit/hash/pending-deployment fields as config and rules mutations. Do not write prompt files directly from the frontend.

- [ ] **Step 4: Update the Config page**

Show profile ID, file path, validation errors, commit/hash and pending deployment after save. Preserve secrets status display without rendering secret values.

- [ ] **Step 5: Run focused verification**

Run: `pytest tests/api/test_mbi_api.py -k 'config or prompt' -q` and `pytest tests/api/test_profile_transactions.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add mbi_api/routes/config.py mbi_api/profile_transactions.py ui/frontend/src/api.ts ui/frontend/src/pages/ConfigPage.tsx tests/api/test_mbi_api.py tests/api/test_profile_transactions.py
git commit -m "feat: make config and prompt management profile scoped"
```

### Task 3: Khôi phục đầy đủ rules và catalogs theo profile

**Files:**
- Modify: `mbi_api/routes/rules.py`
- Modify: `ui/frontend/src/api.ts`
- Modify: `ui/frontend/src/types.ts`
- Modify: `ui/frontend/src/pages/RulesPage.tsx`
- Modify: `tests/ui/test_incident_feed_and_rules.py`
- Modify: `tests/api/test_mbi_api.py`

**Interfaces:**
- Existing rule endpoints remain profile-scoped: list, raw read, add, update, delete, toggle.
- Add typed catalog endpoints only if the current rules document does not expose mutation capability: `GET/PUT /api/profiles/{id}/rules/catalogs`.
- Rule mutation responses contain `profile_id`, `commit`, `bundle_hash` and `deployment_state`.

- [ ] **Step 1: Add failing tests for complete rule lifecycle**

```python
def test_rules_support_add_update_toggle_delete_and_catalogs(client, profile_id):
    assert client.post(f"/api/profiles/{profile_id}/rules", json={"id": "demo", "priority": "high", "description": "Demo", "enabled": True}).status_code == 201
    assert client.put(f"/api/profiles/{profile_id}/rules/demo", json={"description": "Updated"}).status_code == 200
    assert client.post(f"/api/profiles/{profile_id}/rules/demo/toggle", json={"enabled": False}).status_code == 200
    assert client.delete(f"/api/profiles/{profile_id}/rules/demo", json={"confirmed": True}).status_code == 200
```

Run: `pytest tests/ui/test_incident_feed_and_rules.py -q`

Expected: FAIL for missing catalog or incomplete HTTP/UI behavior.

- [ ] **Step 2: Inspect and preserve rules document schema**

Use `ui/_lib/rules_manager.py` as the serializer/parser boundary. Do not hand-build TOML in route handlers beyond the existing transaction input.

- [ ] **Step 3: Add catalog read/write only where absent**

Expose catalog operations through the same profile transaction. Validate catalog names and item lists, reject path traversal and empty identifiers, and include commit metadata.

- [ ] **Step 4: Complete the Rules page**

Add search, priority filter, enabled toggle, add/edit/delete forms, criteria fields, catalog editor, validation feedback and pending deployment feedback. Keep the active profile explicit.

- [ ] **Step 5: Run focused verification**

Run: `pytest tests/ui/test_incident_feed_and_rules.py -q` and `pytest tests/api/test_mbi_api.py -k rules -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add mbi_api/routes/rules.py ui/frontend/src/api.ts ui/frontend/src/types.ts ui/frontend/src/pages/RulesPage.tsx tests/ui/test_incident_feed_and_rules.py tests/api/test_mbi_api.py
git commit -m "feat: restore profile scoped rules and catalog management"
```

### Task 4: Profile-scoped incidents và operations workspace

**Files:**
- Modify: `mbi_api/routes/incidents.py`
- Modify: `mbi_api/routes/operations.py`
- Modify: `mbi_api/job_store.py`
- Modify: `ui/frontend/src/api.ts`
- Modify: `ui/frontend/src/pages/IncidentsPage.tsx`
- Modify: `ui/frontend/src/pages/OperationsPage.tsx`
- Modify: `tests/api/test_mbi_api.py`
- Modify: `tests/ui/test_operations.py`

**Interfaces:**
- `GET /api/profiles/{profile_id}/incidents` returns only incidents from the selected profile.
- `GET /api/profiles/{profile_id}/operations` returns only jobs for that profile.
- `POST /api/profiles/{profile_id}/operations` accepts only an allowlisted `operation_key` and confirmation payload.
- Job records retain `profile_id`, operation key, status, timestamps, exit code and redacted output.

- [ ] **Step 1: Add failing isolation tests**

```python
def test_incidents_are_isolated_by_profile(client, mti_db, sni_db):
    response = client.get("/api/profiles/sni/incidents")
    assert all(item["profile_id"] == "sni" for item in response.json()["incidents"])

def test_operation_history_is_filtered_by_profile(client):
    response = client.get("/api/profiles/sni/operations")
    assert all(item["profile_id"] == "sni" for item in response.json()["jobs"])
```

Run: `pytest tests/api/test_mbi_api.py -k 'incident or operation' -q` and `pytest tests/ui/test_operations.py -q`

Expected: FAIL where current pages still rely on global active profile or default paths.

- [ ] **Step 2: Normalize incident database resolution**

Make profile bundle/runtime configuration the first lookup source, preserve existing compatibility paths only as read fallbacks, and return `profile_id` in every item response.

- [ ] **Step 3: Expose allowlisted profile operations**

Ensure every frontend operation has a profile path and that `build_operation_argv` receives exactly one profile ID. Keep raw command execution unavailable to the HTTP API.

- [ ] **Step 4: Add profile filters to the existing pages**

Use the selected profile from App state, pass it explicitly to API calls, show operation risk/confirmation, and display job output through the existing redaction path.

- [ ] **Step 5: Run focused verification**

Run: `pytest tests/api/test_mbi_api.py -k 'incident or operation' -q` and `pytest tests/ui/test_operations.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add mbi_api/routes/incidents.py mbi_api/routes/operations.py mbi_api/job_store.py ui/frontend/src/api.ts ui/frontend/src/pages/IncidentsPage.tsx ui/frontend/src/pages/OperationsPage.tsx tests/api/test_mbi_api.py tests/ui/test_operations.py
git commit -m "feat: scope incidents and operations to profiles"
```

### Task 5: Xây dựng Profile Workspace React và navigation

**Files:**
- Modify: `ui/frontend/src/pages/ProfilesPage.tsx`
- Modify: `ui/frontend/src/App.tsx`
- Modify: `ui/frontend/src/components/Sidebar.tsx`
- Modify: `ui/frontend/src/api.ts`
- Modify: `ui/frontend/src/types.ts`
- Create: `ui/frontend/src/components/ProfileStatusStrip.tsx`
- Create: `ui/frontend/src/components/ProfileWorkspaceTabs.tsx`

**Interfaces:**
- `ProfilesPage` owns profile selection, registry filtering, create/edit/delete and the selected profile ID.
- `ProfileStatusStrip` is read-only and consumes the `Profile` contract from Task 1.
- `ProfileWorkspaceTabs` receives `{ profileId: string }` and renders links/actions for Overview, Config, Rules, Incidents and Operations without introducing a global state library.

- [ ] **Step 1: Define the UI state contract**

Keep local React state for `activeProfile`, `selectedTab`, `filter`, `isBusy` and mutation feedback. Pass profile ID through props and URL/query navigation where the current app already supports it.

- [ ] **Step 2: Build the registry view**

Implement search/filter, profile table, three state columns, metrics summary, refresh and actions. Preserve the current create/edit/delete API behavior.

- [ ] **Step 3: Build the workspace shell**

Add status strip and tabs for the old Streamlit capabilities. Tabs should navigate to existing Config, Rules, Incidents and Operations pages with the selected profile, rather than duplicating their editors.

- [ ] **Step 4: Add profile create/edit forms**

Create form covers identity, source/destination, analyzer, mode/schedule and enabled default false. Edit form keeps ID immutable and shows validation errors returned by the API.

- [ ] **Step 5: Add safe delete confirmation**

The confirmation must name the profile, state that config bundle is backed up, and state that operational data is retained. After deletion, select another profile or clear selection.

- [ ] **Step 6: Build frontend verification**

Run from `ui/frontend`:

```bash
npm run build
```

Expected: Vite completes without TypeScript errors and emits updated assets.

- [ ] **Step 7: Commit**

```bash
git add ui/frontend/src/pages/ProfilesPage.tsx ui/frontend/src/App.tsx ui/frontend/src/components/Sidebar.tsx ui/frontend/src/components/ProfileStatusStrip.tsx ui/frontend/src/components/ProfileWorkspaceTabs.tsx ui/frontend/src/api.ts ui/frontend/src/types.ts ui/frontend/dist
git commit -m "feat: add full profile management workspace"
```

### Task 6: Hoàn thiện lifecycle preflight, backup và history

**Files:**
- Modify: `mbi_api/profile_transactions.py`
- Modify: `mbi_api/routes/profiles.py`
- Modify: `ui/frontend/src/api.ts`
- Modify: `ui/frontend/src/types.ts`
- Modify: `ui/frontend/src/pages/ProfilesPage.tsx`
- Modify: `tests/api/test_profile_transactions.py`
- Modify: `tests/api/test_mbi_api.py`

**Interfaces:**
- Add `GET /api/profiles/{id}/delete-preflight` returning runtime units, active state, backup policy and retained operational paths.
- `DELETE /api/profiles/{id}` continues to require `{ "confirmed": true, "actor": "admin" }`.
- Delete response returns commit, backup reference and retained-data summary without secret values.

- [ ] **Step 1: Add failing preflight/delete safety tests**

```python
def test_delete_preflight_lists_units_and_retained_data(client, profile_id):
    response = client.get(f"/api/profiles/{profile_id}/delete-preflight")
    payload = response.json()
    assert payload["profile_id"] == profile_id
    assert "retained_paths" in payload

def test_delete_stops_before_registry_removal_when_unit_stop_fails(monkeypatch, transaction):
    monkeypatch.setattr(transaction, "_deactivate_profile_units", lambda profile_id: False)
    with pytest.raises(ConfigTransactionError):
        transaction.delete_profile("demo", actor="admin", confirmed=True)
```

Run: `pytest tests/api/test_profile_transactions.py -k delete -q`

Expected: FAIL until preflight and failure ordering are explicit.

- [ ] **Step 2: Implement preflight from shared unit/path helpers**

Use `profile_unit_names` and the same profile path resolution as deletion. Never recursively delete operational paths.

- [ ] **Step 3: Enforce stop/disable-before-delete ordering**

The transaction must stop on failure before removing config files. Backup must be created before Git removal, and the response must identify logical backup location without exposing credentials.

- [ ] **Step 4: Add profile history read model**

Expose recent commit/bundle metadata from the existing Git/audit transaction layer. Do not add a second history database.

- [ ] **Step 5: Wire preflight/history into UI**

Show preflight data in the delete modal and show latest commit/hash/history in the workspace overview.

- [ ] **Step 6: Run focused verification**

Run: `pytest tests/api/test_profile_transactions.py -q` and `pytest tests/api/test_mbi_api.py -k profile -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add mbi_api/profile_transactions.py mbi_api/routes/profiles.py ui/frontend/src/api.ts ui/frontend/src/types.ts ui/frontend/src/pages/ProfilesPage.tsx tests/api/test_profile_transactions.py tests/api/test_mbi_api.py
git commit -m "feat: add profile lifecycle preflight and history"
```

### Task 7: Đồng bộ tài liệu vận hành và developer workflow

**Files:**
- Modify: `docs/architecture.md`
- Modify: `docs/control-and-activation.md`
- Modify: `docs/operations-runbook.md`
- Modify: `docs/design-principles.md`
- Modify: `docs/README.md`
- Create: `docs/profile-workspace-guide.md`

**Interfaces:**
- Documentation must describe the same routes, fields, state model and workflows implemented in Tasks 1–6.
- Examples must use a generic `{profile_id}` and must not imply MTI/SNI are special code paths.

- [ ] **Step 1: Document the workspace map**

Explain registry, workspace tabs, profile bundle, runtime state, deployment sync and retained operational data.

- [ ] **Step 2: Document common procedures**

Include exact procedures for creating, editing schedule, changing analyzer, editing prompt, adding/editing/deleting rule, resetting checkpoint, running probe, syncing deployment and deleting profile.

- [ ] **Step 3: Document failure recovery**

Describe `pending`, `failed`, `unknown`, validation errors, failed stop/disable and safe retry behavior.

- [ ] **Step 4: Document secret boundary**

State that secret values are managed over SSH and only configured/missing status is available in Admin Console.

- [ ] **Step 5: Run documentation link/structure checks**

Run: `pytest tests/ui/test_docs.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add docs/architecture.md docs/control-and-activation.md docs/operations-runbook.md docs/design-principles.md docs/README.md docs/profile-workspace-guide.md
git commit -m "docs: document complete profile workspace operations"
```

### Task 8: Full verification and release gate

**Files:**
- Modify only files required to fix verification failures.

- [ ] **Step 1: Run backend focused suites**

```bash
pytest tests/api/test_mbi_api.py tests/api/test_profile_transactions.py tests/ui/test_profiles_manager.py tests/ui/test_operations.py tests/ui/test_incident_feed_and_rules.py -q
```

Expected: all selected tests pass.

- [ ] **Step 2: Run architecture and configuration checks**

```bash
pytest tests/architecture tests/configuration tests/composition -q
```

Expected: all existing architecture/profile isolation checks pass.

- [ ] **Step 3: Build the frontend**

```bash
Set-Location ui/frontend
npm run build
Set-Location ../..
```

Expected: Vite build succeeds and generated `dist` matches the source build.

- [ ] **Step 4: Run the complete test suite**

```bash
pytest -q
```

Expected: no regression outside the workspace feature.

- [ ] **Step 5: Review the final diff**

```bash
git diff HEAD~8..HEAD --stat
git diff --check HEAD~8..HEAD
git status --short
```

Expected: only implementation/docs assets are changed; local `.venv/` remains untracked and is not staged.

- [ ] **Step 6: Commit any verification-only fixes**

Use `git status --short` to identify the verification-fixed paths, then run
`git add` with that explicit file list and commit with message
`fix: close profile workspace verification findings`. Never stage `.venv/`,
secrets, runtime databases, reports or generated operational data.

## Execution order

Tasks must be completed in order because each later task consumes the typed
contracts and profile-scoped behavior from the previous task:

```text
1 Read model
  -> 2 Config/prompts
  -> 3 Rules/catalogs
  -> 4 Incidents/operations
  -> 5 React workspace
  -> 6 Lifecycle safety/history
  -> 7 Documentation
  -> 8 Release verification
```

Each task is independently reviewable and must be committed before starting the
next task. Production deployment is outside this plan and requires a separate
explicit deployment instruction after the release gate passes.
