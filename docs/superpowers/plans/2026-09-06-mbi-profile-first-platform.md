# MBI Profile-First Platform Implementation Plan

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chuyển codebase thành nền tảng MBI trung lập, profile-first, vận hành MTI/SNI độc lập, dùng Admin Console làm control plane tập trung và bật Incident Registry `enforce` trên production.

**Architecture:** Python core được đổi tên thành `mbi` và chỉ phụ thuộc các port trung lập. Mỗi thư mục `config/profiles/<id>` là một bundle self-contained được tự khám phá, có state và systemd unit riêng; Admin Console quản lý mọi profile qua API bắt buộc profile scope. Shared runtime/provider credentials nằm ở platform boundary, còn state, lock, work, report, config, prompt và rule thuộc riêng từng profile.

**Tech Stack:** Python 3.12, frozen dataclass/Protocol, TOML, SQLite, aiohttp, Telethon, Starlette/Uvicorn, React 18, TypeScript, Vite, systemd, POSIX shell.

**Spec:** `docs/superpowers/specs/2026-09-06-mbi-profile-first-platform-design.md`

## Global Constraints

- MBI nghĩa là MB Intelligence; MTI nghĩa là MB Threat Intelligence; SNI nghĩa là Service Intelligence.
- Không có profile mặc định; mọi operation nghiệp vụ bắt buộc nhận `profile_id`.
- Không hard-code `mti`, `sni` hoặc `Codex` trong domain, application, profile discovery hay deployment compiler.
- Mỗi profile tự chứa đầy đủ config; không merge runtime defaults từ profile khác hoặc file defaults chung.
- MTI database là `/var/lib/mti-state.sqlite`; SNI database là `/var/lib/sni/sni-state.sqlite`.
- MTI chạy triggered Thứ Hai–Thứ Sáu, 07:00–18:00, mỗi 60 phút.
- SNI chạy triggered Thứ Hai–Thứ Sáu, 08:00–19:00, mỗi 10 phút.
- Cả hai profile dùng `incidents.mode = "enforce"` và lịch sử shadow làm baseline.
- Admin Console không được đọc hoặc sửa secret; system administrator sửa `/etc/mbi/mbi.env` qua SSH.
- Không giữ compatibility alias cho package, CLI, service user hoặc systemd unit cũ sau cutover.
- Không reset checkpoint, bootstrap lại hoặc đọc lại backlog trong migration.
- Chỉ chạy focused tests sau từng task; chạy full quality gate đúng một lần trước production cutover.

---

## File Structure

### Core và configuration

- Move `mti_digest/` → `mbi/`: package trung lập của application.
- Create `mbi/configuration/discovery.py`: scan và validate `profiles/*/profile.toml`.
- Modify `mbi/configuration/models.py`: `ProfileConfig`, `ProfileMetadata`, typed runtime và provider mappings.
- Modify `mbi/configuration/loader.py`: load bundle self-contained theo profile directory.
- Modify `mbi/composition/application.py`: application luôn gắn một profile rõ ràng.
- Modify `mbi/composition/registry.py`: builder nhận provider config của adapter được chọn.
- Modify `mbi/composition/builtins.py`: đăng ký adapter, không chọn profile/provider ngầm.

### Profile bundles

- Delete `config/channel_profiles.json` và config root mang semantics profile mặc định.
- Create `config/platform.toml`: đường dẫn shared runtime/control plane, không chứa business profile.
- Create đầy đủ `config/profiles/mti/*.toml` và `config/profiles/sni/*.toml`.
- Create `config/templates/profile/`: skeleton trung lập cho Admin Console.

### Deployment và operations

- Modify `mbi/deployment/models.py`: `PlatformPaths`, `ProfileDeploymentSpec`.
- Modify `mbi/deployment/systemd_compiler.py`: compile `mbi-<id>.*` cho một hoặc mọi profile.
- Rename các script có tên MTI-specific thành script MBI/profile-scoped.
- Modify `deploy.sh`: platform deployment, isolated profile activation và migration command.
- Replace `systemd/mti-*` bằng `systemd/mbi-admin.service` và artefact trung lập.

### Admin Console

- Modify `mbi_api/app.py` và `mbi_api/routes/*`: nested profile API, không fallback MTI.
- Create `mbi_api/profile_transactions.py`: atomic staging/validation/Git commit.
- Modify `mbi_api/executor.py`, `job_store.py`: profile bắt buộc và operation allowlist.
- Modify React API/types/pages: platform overview và profile scope rõ ràng.
- Delete Streamlit entrypoint/pages sau khi React/API đã bao phủ chức năng active.

### Migration, docs và tests

- Create `scripts/migrate_mbi_layout.py`: migration idempotent có backup/validation.
- Update focused tests tương ứng; rename import `mti_digest` → `mbi`.
- Rewrite active handbook để phản ánh runtime mới; xoá historical Streamlit plans/specs sau khi nội dung cần thiết đã hợp nhất.

---

### Task 1: Rename the application package and remove MTI identity from the platform shell

**Files:**
- Move: `mti_digest/` → `mbi/`
- Modify: `pyproject.toml`
- Modify: `scripts/*.py`
- Modify: `mbi_api/**/*.py`
- Modify: `ui/**/*.py`
- Modify: `tests/**/*.py`
- Test: `tests/architecture/test_dependency_rules.py`

**Interfaces:**
- Consumes: current `mti_digest` package public surface.
- Produces: import root `mbi`, CLI `python -m mbi`, project distribution `mb-intelligence`.

- [ ] **Step 1: Add a failing architecture assertion for the old package name**

```python
def _tracked_python_and_toml_text() -> str:
    paths = tuple(ROOT.rglob("*.py")) + tuple(ROOT.rglob("*.toml"))
    return "\n".join(path.read_text(encoding="utf-8") for path in paths)

def test_platform_uses_mbi_package_name() -> None:
    assert not (ROOT / "mti_digest").exists()
    assert (ROOT / "mbi" / "__main__.py").is_file()
    tracked = _tracked_python_and_toml_text()
    assert "from mti_digest" not in tracked
    assert "import mti_digest" not in tracked
```

- [ ] **Step 2: Run the focused architecture test and confirm the intended failure**

Run: `uv run pytest tests/architecture/test_dependency_rules.py::test_platform_uses_mbi_package_name -q`  
Expected: FAIL because `mti_digest/` still exists.

- [ ] **Step 3: Perform the mechanical package rename**

```bash
git mv mti_digest mbi
rg -l 'mti_digest' --glob '*.py' --glob '*.toml' --glob '*.sh' | xargs sed -i 's/mti_digest/mbi/g'
```

Set in `pyproject.toml`:

```toml
[project]
name = "mb-intelligence"
description = "MBI — profile-first intelligence platform"
```

Do not rename profile content that correctly identifies MTI or SNI.

- [ ] **Step 4: Verify imports and CLI entrypoint**

Run: `uv run python -c "import mbi; import mbi.cli"`  
Expected: exit 0.

Run: `uv run pytest tests/architecture tests/test_cli.py -q`  
Expected: PASS after updating test imports and expected command path.

- [ ] **Step 5: Commit the neutral package shell**

```bash
git add pyproject.toml mbi mbi_api ui scripts tests
git commit -m "refactor: rename platform core to mbi"
```

### Task 2: Replace hard-coded profile catalog with directory discovery

**Files:**
- Create: `mbi/configuration/discovery.py`
- Modify: `mbi/domain/profile.py`
- Modify: `mbi/configuration/__init__.py`
- Delete: `mbi/configuration/profiles.py`
- Delete: `config/channel_profiles.json`
- Create: `config/profiles/mti/profile.toml`
- Create: `config/profiles/sni/profile.toml`
- Test: `tests/configuration/test_profile_discovery.py`
- Test: `tests/domain/test_profile.py`

**Interfaces:**
- Consumes: root `Path` của `config/profiles`.
- Produces: `ProfileMetadata`, `discover_profiles(root)`, `load_profile(root, profile_id)`.

- [ ] **Step 1: Write discovery tests without MTI/SNI defaults**

```python
def test_discover_profiles_reads_manifests_without_defaults(tmp_path: Path) -> None:
    _write_profile(tmp_path, "alpha", enabled=True)
    _write_profile(tmp_path, "beta", enabled=False)
    profiles = discover_profiles(tmp_path)
    assert tuple(profile.id for profile in profiles) == ("alpha", "beta")
    assert profiles[0].enabled is True
    assert profiles[1].enabled is False

def test_load_profile_rejects_unknown_id(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown profile: missing"):
        load_profile(tmp_path, "missing")
```

- [ ] **Step 2: Run the discovery tests and confirm missing API failures**

Run: `uv run pytest tests/configuration/test_profile_discovery.py tests/domain/test_profile.py -q`  
Expected: FAIL because `ProfileMetadata` and directory discovery do not exist.

- [ ] **Step 3: Implement the minimal immutable profile contract**

```python
@dataclass(frozen=True, slots=True)
class ProfileMetadata:
    id: str
    name: str
    domain: str
    description: str
    enabled: bool
    config_version: int

def discover_profiles(root: Path) -> tuple[ProfileMetadata, ...]:
    manifests = sorted(root.glob("*/profile.toml"))
    profiles = tuple(_load_manifest(path) for path in manifests)
    _validate_unique_ids(profiles)
    return profiles

def load_profile(root: Path, profile_id: str) -> ProfileMetadata:
    matches = {item.id: item for item in discover_profiles(root)}
    try:
        return matches[profile_id]
    except KeyError as error:
        raise ConfigError(f"unknown profile: {profile_id}") from error
```

Manifest format:

```toml
[profile]
id = "mti"
name = "MTI — MB Threat Intelligence"
domain = "Threat Intelligence"
description = "Giám sát và phân tích mối đe doạ đối với MB."
enabled = true
config_version = 1
```

- [ ] **Step 4: Remove JSON/default fallback and verify deterministic discovery**

Run: `uv run pytest tests/configuration/test_profile_discovery.py tests/domain/test_profile.py -q`  
Expected: PASS; an empty directory returns an empty tuple, never built-in profiles.

- [ ] **Step 5: Commit profile discovery**

```bash
git add mbi/configuration mbi/domain config/profiles tests/configuration tests/domain
git rm config/channel_profiles.json
git commit -m "refactor: discover profiles from self-contained manifests"
```

### Task 3: Make every profile bundle self-contained and strictly typed

**Files:**
- Modify: `mbi/configuration/models.py`
- Modify: `mbi/configuration/loader.py`
- Modify: `mbi/configuration/validation.py`
- Create: `config/platform.toml`
- Create/Modify: `config/profiles/mti/{service,runtime,components,providers,pipeline,resilience,retention,incidents,rules}.toml`
- Create/Modify: `config/profiles/sni/{service,runtime,components,providers,pipeline,resilience,retention,incidents,rules}.toml`
- Create: `config/templates/profile/*`
- Delete: root profile config files no longer owned by platform
- Test: `tests/configuration/test_profile_bundle.py`
- Modify: `tests/test_configuration.py`

**Interfaces:**
- Consumes: `load_profile_config(profile_directory: Path, environ: Mapping[str, str])`.
- Produces: immutable `ProfileConfig` with `metadata`, `service`, `runtime`, `components`, `providers`, `pipeline`, `resilience`, `retention`, `incidents`, `rules`, `bundle_hash`.

- [ ] **Step 1: Write tests for fixed-file self-contained bundles and path conflicts**

```python
def test_profile_bundle_loads_without_parent_defaults(profile_dir: Path) -> None:
    config = load_profile_config(profile_dir, ENV)
    assert config.metadata.id == "alpha"
    assert config.runtime.database == Path("/var/lib/alpha/alpha-state.sqlite")

def test_two_enabled_profiles_cannot_share_runtime_paths(config_root: Path) -> None:
    _write_two_profiles(config_root, database="/var/lib/shared.sqlite")
    with pytest.raises(ConfigError, match="database path is shared"):
        load_platform_inventory(config_root, ENV)
```

- [ ] **Step 2: Run configuration tests and confirm they fail on the current include model**

Run: `uv run pytest tests/configuration/test_profile_bundle.py tests/test_configuration.py -q`  
Expected: FAIL because root includes and `ProductionConfig` are still required.

- [ ] **Step 3: Introduce the runtime and provider-neutral config types**

```python
@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    database: Path
    work_directory: Path
    report_directory: Path
    lock_directory: Path

@dataclass(frozen=True, slots=True)
class ComponentSettings:
    source: str
    analyzer: str
    renderer: str
    publisher: str
    state_store: str
    report_store: str

@dataclass(frozen=True, slots=True)
class ProfileConfig:
    metadata: ProfileMetadata
    service: ServiceSettings
    runtime: RuntimeSettings
    components: ComponentSettings
    providers: Mapping[str, Mapping[str, JsonValue]]
    pipeline: PipelineSettings
    resilience: ResilienceSettings
    retention: RetentionSettings
    incidents: IncidentSettings
    rules: RuleSettings
    bundle_hash: str

def load_platform_inventory(
    config_root: Path,
    environ: Mapping[str, str],
) -> tuple[ProfileConfig, ...]:
    configs = tuple(
        load_profile_config(config_root / profile.id, environ)
        for profile in discover_profiles(config_root)
        if profile.enabled
    )
    validate_runtime_path_uniqueness(configs)
    return configs
```

`providers.toml` stores adapter sections by key; the loader interpolates only allowlisted placeholders and preserves immutable mappings. Concrete builders validate required fields.

- [ ] **Step 4: Materialize complete MTI and SNI bundles**

Set exact runtime and schedule values:

```toml
# MTI runtime.toml
[runtime]
database = "/var/lib/mti-state.sqlite"
work_directory = "/var/lib/mti/work"
report_directory = "/var/lib/mti/reports"
lock_directory = "/var/lib/mti/locks"
```

```toml
# SNI runtime.toml
[runtime]
database = "/var/lib/sni/sni-state.sqlite"
work_directory = "/var/lib/sni/work"
report_directory = "/var/lib/sni/reports"
lock_directory = "/var/lib/sni/locks"
```

Set profile-owned triggered schedules to `07:00–18:00/60` and `08:00–19:00/10`. Set both profile-owned incident files to `mode = "enforce"`.

- [ ] **Step 5: Validate both real bundles and the neutral template**

Run: `uv run pytest tests/configuration/test_profile_bundle.py tests/test_configuration.py -q`  
Expected: PASS.

Run: `uv run python -m mbi validate --profile mti` and `uv run python -m mbi validate --profile sni` after Task 7 adds the final CLI; until then call `load_profile_config()` in a Python one-liner.

- [ ] **Step 6: Commit self-contained profile bundles**

```bash
git add mbi/configuration config tests/configuration tests/test_configuration.py
git commit -m "refactor: make profile configuration self-contained"
```

### Task 4: Make composition explicit and adapter-neutral

**Files:**
- Modify: `mbi/composition/application.py`
- Modify: `mbi/composition/registry.py`
- Modify: `mbi/composition/builtins.py`
- Modify: `mbi/adapters/analysis/codex.py`
- Modify: source/publisher builders that currently consume typed Telegram/Codex settings
- Test: `tests/composition/test_profile_application.py`
- Test: `tests/composition/test_registry.py`
- Test: `tests/contracts/test_analyzer_contract.py`

**Interfaces:**
- Consumes: `ProfileConfig` and `ProfileMetadata` from Tasks 2–3.
- Produces: `build_profile_application(profile_id, environ, config_root=Path("config/profiles")) -> Application`; `Application.profile` is non-optional.

- [ ] **Step 1: Write tests that reject implicit profile construction**

```python
def test_application_requires_explicit_profile(tmp_path: Path) -> None:
    app = build_profile_application("alpha", ENV, config_root=tmp_path)
    assert app.profile.id == "alpha"
    assert app.profile_id == "alpha"

def test_unknown_analyzer_fails_during_composition(profile_dir: Path) -> None:
    _set_component(profile_dir, "analyzer", "missing")
    with pytest.raises(ConfigError, match="unknown analyzer: missing"):
        build_profile_application("alpha", ENV, config_root=profile_dir.parent)
```

- [ ] **Step 2: Run focused composition tests**

Run: `uv run pytest tests/composition tests/contracts/test_analyzer_contract.py -q`  
Expected: FAIL on optional/default profile behavior and typed Codex coupling.

- [ ] **Step 3: Change registry builders to accept adapter-owned settings**

```python
class AnalyzerBuilder(Protocol):
    def __call__(
        self,
        settings: Mapping[str, JsonValue],
        resilience: ResilienceSettings,
        work_directory: Path,
    ) -> Analyzer: ...

def build_profile_application(
    profile_id: str,
    environ: Mapping[str, str],
    *,
    config_root: Path = Path("config/profiles"),
) -> Application:
    metadata = load_profile(config_root, profile_id)
    config = load_profile_config(config_root / metadata.id, environ)
    return ApplicationFactory(create_builtin_registry()).create(metadata, config)
```

`Application.profile` becomes `ProfileMetadata`, not `ProfileMetadata | None`; remove `profile_id -> "mti"` fallback and genericize report/probe naming.

- [ ] **Step 4: Confine Codex runtime details to its adapter builder**

Codex provider settings contain:

```toml
[providers.codex]
binary = "${MBI_CODEX_BIN}"
model = "gpt-5.6-luna"
runtime_directory = "/var/lib/mbi/providers/codex"
```

The Codex builder maps `runtime_directory` to `CODEX_HOME` only in the subprocess environment. No deployment class imports or names Codex.

- [ ] **Step 5: Run composition and contract tests**

Run: `uv run pytest tests/composition tests/contracts/test_analyzer_contract.py tests/test_codex.py -q`  
Expected: PASS.

- [ ] **Step 6: Commit explicit composition**

```bash
git add mbi/composition mbi/adapters tests/composition tests/contracts tests/test_codex.py
git commit -m "refactor: make profile composition provider neutral"
```

### Task 5: Bind operational state, locks and reports exclusively to profile runtime config

**Files:**
- Modify: `mbi/composition/application.py`
- Modify: `mbi/composition/builtins.py`
- Modify: `mbi/adapters/state/sqlite_store.py`
- Modify: `mbi/application/run_digest.py`
- Remove production use of filesystem checkpoint/manifest repositories
- Test: `tests/contracts/test_sqlite_operational_store.py`
- Create: `tests/acceptance/test_profile_runtime_isolation.py`

**Interfaces:**
- Consumes: `RuntimeSettings.database/work_directory/report_directory/lock_directory`.
- Produces: one `SQLiteOperationalStore` and filesystem report/lock boundary per profile.

- [ ] **Step 1: Write an isolation acceptance test**

```python
async def test_profiles_never_share_state_or_artifacts(tmp_path: Path) -> None:
    alpha = _build_profile(tmp_path, "alpha")
    beta = _build_profile(tmp_path, "beta")
    await alpha.run(dry_run=True)
    assert alpha.config.runtime.database != beta.config.runtime.database
    assert alpha.config.runtime.lock_directory != beta.config.runtime.lock_directory
    assert not list(beta.config.runtime.report_directory.glob("*alpha*"))
```

- [ ] **Step 2: Run state/isolation tests and confirm current MTI special case fails**

Run: `uv run pytest tests/contracts/test_sqlite_operational_store.py tests/acceptance/test_profile_runtime_isolation.py -q`  
Expected: FAIL where composition derives MTI state from the base directory.

- [ ] **Step 3: Build repositories only from explicit runtime paths**

```python
store = SQLiteOperationalStore(config.runtime.database)
store.initialize()
lock_path = config.runtime.lock_directory / "run.lock"
report_store = FilesystemReportAdapter(
    config.runtime.report_directory,
    config.retention.report_days,
)
```

Do not construct `mti-state.sqlite`, `state.json`, `manifests/` or profile subdirectories in composition. Keep legacy readers only inside migration code until Task 10.

- [ ] **Step 4: Preserve unified transaction/outbox ordering**

Verify `RunDigest._execute_unified()` still commits incident, observation, run, outbox and checkpoint in one SQLite transaction, then drains committed outbox before fetching the next batch.

Run: `uv run pytest tests/application/test_run_digest.py tests/application/test_outbox.py tests/contracts/test_sqlite_operational_store.py tests/acceptance/test_profile_runtime_isolation.py -q`  
Expected: PASS.

- [ ] **Step 5: Commit profile state isolation**

```bash
git add mbi/application mbi/adapters/state mbi/composition tests/application tests/contracts tests/acceptance
git commit -m "refactor: isolate operational state by profile"
```

### Task 6: Finalize incident enforcement and authoritative-source policy

**Files:**
- Modify: `mbi/application/incidents.py`
- Modify: `mbi/adapters/report/markdown.py`
- Modify: `mbi/configuration/models.py`
- Modify: profile `incidents.toml` files
- Test: `tests/application/test_incident_enforcement.py`
- Test: `tests/application/test_incident_resolver.py`
- Test: `tests/acceptance/test_incident_production_gate.py`

**Interfaces:**
- Consumes: migrated shadow incidents and profile-owned `IncidentSettings(mode="enforce")`.
- Produces: deterministic `new`, `duplicate`, `material_update`, `uncertain` projection.

- [ ] **Step 1: Add exact policy tests**

```python
def test_new_authoritative_article_is_material_update() -> None:
    decision = resolve(existing_incident(), observation(source="cisa.gov", same_url=False))
    assert decision.kind == "material_update"
    assert "authoritative_confirmation" in decision.material_facts

def test_exact_authoritative_republication_is_duplicate() -> None:
    decision = resolve(existing_incident(), observation(source="cisa.gov", same_url=True))
    assert decision.kind == "duplicate"

def test_uncertain_never_suppresses() -> None:
    assert project(uncertain_decision()).visible is True
```

- [ ] **Step 2: Run incident tests and observe any semantic gap**

Run: `uv run pytest tests/application/test_incident_resolver.py tests/application/test_incident_enforcement.py tests/acceptance/test_incident_production_gate.py -q`  
Expected: exact duplicate, authoritative confirmation and fail-open behavior all pass after minimal resolver changes.

- [ ] **Step 3: Normalize incident mode naming**

Only `shadow` and `enforce` are valid enum values. Remove comments/UI labels that call enforce `active`. Both real profile bundles set `enforce`; neutral template defaults to `shadow` so a new profile must collect evidence before activation.

- [ ] **Step 4: Verify report projection and commit**

Run: `uv run pytest tests/application/test_incident_resolver.py tests/application/test_incident_enforcement.py tests/acceptance/test_incident_production_gate.py tests/test_report.py -q`  
Expected: PASS.

```bash
git add mbi/application mbi/adapters/report mbi/configuration config/profiles config/templates tests/application tests/acceptance tests/test_report.py
git commit -m "feat: enforce incident-aware reporting per profile"
```

### Task 7: Make CLI and maintenance tooling explicitly profile-scoped

**Files:**
- Modify: `mbi/cli.py`
- Rename: `scripts/analyze_recent_mti.py` → `scripts/analyze_recent.py`
- Rename: `scripts/export_unread_mti.py` → `scripts/export_unread.py`
- Rename: `scripts/rebase_recent_mti.py` → `scripts/rebase_recent.py`
- Rename: `scripts/mti_admin_privileged.py` → `scripts/mbi_admin_privileged.py`
- Modify: `scripts/production_client.py`, `reset_checkpoint_to_latest.py`, readiness/session scripts
- Test: `tests/test_cli.py`
- Modify: `tests/scripts/*`

**Interfaces:**
- Consumes: `build_profile_application(profile_id, environ)`.
- Produces: every business/status/maintenance command requires `--profile`; `profiles` remains platform-scoped.

- [ ] **Step 1: Add CLI tests for missing profile rejection**

```python
@pytest.mark.parametrize("command", ["validate", "status", "bootstrap", "run", "realtime", "probe-delivery"])
def test_profile_operation_requires_profile(command: str) -> None:
    result = main([command], deps=fake_dependencies())
    assert result == 2
    assert "--profile is required" in stderr()
```

- [ ] **Step 2: Run CLI/script tests and confirm default-MTI behavior fails the new contract**

Run: `uv run pytest tests/test_cli.py tests/scripts -q`  
Expected: FAIL because commands still accept `--config` or default to MTI.

- [ ] **Step 3: Simplify command resolution**

```python
def _require_profile(arguments: argparse.Namespace, parser: argparse.ArgumentParser) -> str:
    profile_id = getattr(arguments, "profile", None)
    if not profile_id:
        parser.error("--profile is required")
    return str(profile_id)
```

Remove operational `--config` entrypoints. Scripts accept `--profile` only and use neutral names/output titles.

- [ ] **Step 4: Verify both real profiles through CLI**

Run: `uv run python -m mbi profiles`  
Expected: lists MTI and SNI from manifests.

Run: `uv run pytest tests/test_cli.py tests/scripts tests/test_production_readiness.py -q`  
Expected: PASS.

- [ ] **Step 5: Commit explicit CLI profile scope**

```bash
git add mbi/cli.py scripts tests/test_cli.py tests/scripts tests/test_production_readiness.py
git commit -m "refactor: require profile scope for operations"
```

### Task 8: Compile generic per-profile systemd plans and two deployment scopes

**Files:**
- Modify: `mbi/deployment/models.py`
- Modify: `mbi/deployment/systemd_compiler.py`
- Modify: `deploy.sh`
- Replace: `systemd/mti-admin.service` → `systemd/mbi-admin.service`
- Replace: `systemd/mti-admin.sudoers` → `systemd/mbi-admin.sudoers`
- Delete: checked-in `systemd/mti-digest.*`
- Test: `tests/deployment/test_systemd_compiler.py`
- Rename/Modify: `tests/operations/test_mti_admin_service.py` → `tests/operations/test_mbi_admin_service.py`

**Interfaces:**
- Consumes: `ProfileMetadata`, `ProfileConfig`, shared `PlatformPaths`.
- Produces: `compile_profile(profile, config) -> DeploymentPlan`, `compile_platform(profiles) -> PlatformDeploymentPlan`.

- [ ] **Step 1: Write exact unit and schedule tests**

```python
def test_compiler_generates_profile_scoped_units() -> None:
    plan = compiler.compile_profile(profile("alpha"), config(interval=10))
    assert tuple(unit.name for unit in plan.units) == ("mbi-alpha.service", "mbi-alpha.timer")
    service = plan.unit("mbi-alpha.service").content
    assert "python -m mbi run --profile alpha" in service
    assert "CODEX_HOME" not in service
```

Assert MTI has 12 calendars from 07:00 through 18:00 and SNI has 67 calendars from 08:00 through 19:00 at 10-minute intervals, both inclusive.

- [ ] **Step 2: Run deployment tests and confirm MTI-specific defaults fail**

Run: `uv run pytest tests/deployment/test_systemd_compiler.py tests/operations/test_mbi_admin_service.py -q`  
Expected: FAIL until unit naming, service user and paths become generic.

- [ ] **Step 3: Introduce neutral deployment models**

```python
@dataclass(frozen=True, slots=True)
class PlatformPaths:
    service_user: str = "mbi"
    service_group: str = "mbi"
    runtime_directory: PurePosixPath = PurePosixPath("/var/lib/mbi/runtime")
    environment_file: PurePosixPath = PurePosixPath("/etc/mbi/mbi.env")
    python: PurePosixPath = PurePosixPath("/var/lib/mbi/runtime/.venv/bin/python")

@dataclass(frozen=True, slots=True)
class ProfileDeploymentSpec:
    profile_id: str
    work_directory: PurePosixPath
    writable_paths: tuple[PurePosixPath, ...]
```

Systemd unit uses `User=mbi`, `EnvironmentFile=/etc/mbi/mbi.env`, explicit profile work/writable paths and no analyzer-specific environment lines.

- [ ] **Step 4: Add platform and isolated profile deploy commands**

`deploy.sh sync` stages/validates all enabled profiles before switching shared runtime. `deploy.sh activate-profile <id>` validates and installs only units for that profile. Both commands snapshot affected units and rollback their own scope.

- [ ] **Step 5: Run deployment/operations tests**

Run: `uv run pytest tests/deployment tests/operations tests/test_operations.py -q`  
Expected: PASS and no active artefact contains `mti-digest` or `mti-admin`.

- [ ] **Step 6: Commit generic deployment**

```bash
git add mbi/deployment deploy.sh systemd tests/deployment tests/operations tests/test_operations.py
git commit -m "refactor: deploy independent mbi profile units"
```

### Task 9: Turn Admin API into the centralized profile control plane

**Files:**
- Create: `mbi_api/profile_transactions.py`
- Modify: `mbi_api/app.py`
- Modify: `mbi_api/executor.py`
- Modify: `mbi_api/job_store.py`
- Modify: `mbi_api/routes/{profiles,telemetry,incidents,rules,config,operations,reports}.py`
- Modify: reusable helpers under `ui/_lib/`
- Test: `tests/api/test_mbi_api.py`
- Test: `tests/ui/test_audit.py`

**Interfaces:**
- Consumes: directory discovery, profile loader and allowlisted operations.
- Produces: nested `/api/profiles/{profile_id}/...` API; `ProfileConfigTransaction.commit()`.

- [ ] **Step 1: Write API tests for mandatory profile scope and secret denial**

```python
async def test_profile_endpoint_never_defaults_to_mti(client: AsgiClient) -> None:
    response = await client.get("/api/incidents")
    assert response.status_code == 404

async def test_config_api_never_returns_secret_values(client: AsgiClient) -> None:
    response = await client.get("/api/profiles/mti/config")
    assert "bot_token_value" not in response.text
    assert response.json()["secrets"]["MTI_BOT_TOKEN"] in {"configured", "missing"}
```

- [ ] **Step 2: Run API tests and confirm current query-string/default behavior fails**

Run: `uv run pytest tests/api/test_mbi_api.py tests/ui/test_audit.py -q`  
Expected: FAIL because routes currently default `profile_id` to `mti`.

- [ ] **Step 3: Implement atomic profile configuration transactions**

```python
class ProfileConfigTransaction:
    def commit(self, profile_id: str, changes: Mapping[Path, str], actor: str) -> str:
        staging = self._stage_complete_profile(profile_id, changes)
        load_profile_config(staging, self._environment)
        self._replace_profile_directory(profile_id, staging)
        commit = self._git.commit_profile(profile_id, actor)
        self._audit.append(profile_id, actor, commit)
        return commit
```

The transaction writes all requested config/prompt/rule files in one atomic directory replacement and one Git commit. It never edits `/etc/mbi/mbi.env`.

- [ ] **Step 4: Implement platform inventory and nested routes**

Register only nested profile routes from the spec. `GET /api/profiles` returns all discovered metadata plus status. Platform overview aggregates profile telemetry; operation/job rows require a non-empty profile except platform deployment operations explicitly marked platform-scoped.

- [ ] **Step 5: Implement safe create/delete lifecycle**

Create clones `config/templates/profile` into staging, writes manifest/bundle, validates and commits without activation. Delete requires confirmation, inactive units and successful backup, then commits removal. Do not protect MTI/SNI by name.

- [ ] **Step 6: Run Admin API focused tests and commit**

Run: `uv run pytest tests/api tests/ui/test_audit.py tests/ui/test_operations.py tests/ui/test_profiles_manager.py -q`  
Expected: PASS.

```bash
git add mbi_api ui/_lib tests/api tests/ui
git commit -m "feat: centralize profile management in mbi admin api"
```

### Task 10: Update React Console and remove the active Streamlit surface

**Files:**
- Modify: `ui/frontend/src/api.ts`
- Modify: `ui/frontend/src/types.ts`
- Modify: `ui/frontend/src/App.tsx`
- Modify: `ui/frontend/src/pages/*.tsx`
- Delete: `ui/streamlit_app.py`
- Delete: `ui/app_pages/`
- Delete/Modify: obsolete Streamlit tests
- Modify: `pyproject.toml` to remove Streamlit if no remaining import exists
- Rebuild: `ui/frontend/dist/`

**Interfaces:**
- Consumes: nested Admin API from Task 9.
- Produces: platform overview plus explicit profile-scoped management UI.

- [ ] **Step 1: Update frontend contract types**

```ts
export interface ProfileSummary {
  id: string;
  name: string;
  domain: string;
  enabled: boolean;
  runtime: ProfileRuntimeStatus;
}

export function requireProfileId(profileId?: string): string {
  if (!profileId) throw new Error("Hãy chọn profile trước khi thao tác");
  return profileId;
}
```

- [ ] **Step 2: Route every page through explicit selected profile state**

Overview has platform aggregate and per-profile cards. Config, Prompts, Rules, Incidents, Reports and Operations disable mutation until a profile is selected. Operation confirmations display profile ID, unit and side effects.

- [ ] **Step 3: Remove Streamlit entrypoint after checking remaining imports**

Run: `rg -n 'streamlit|ui\.app_pages|streamlit_app' --glob '!ui/frontend/dist/**'`  
Expected before deletion: only legacy entrypoints/tests/dependency. Delete those files and remove `streamlit` from dependency groups only when the command returns no live import.

- [ ] **Step 4: Build frontend and run API tests**

Run: `npm --prefix ui/frontend run build`  
Expected: TypeScript and Vite build succeed and update `ui/frontend/dist`.

Run: `uv run pytest tests/api -q`  
Expected: PASS.

- [ ] **Step 5: Commit the centralized React Console**

```bash
git add ui pyproject.toml uv.lock tests
git commit -m "feat: make mbi console profile aware"
```

### Task 11: Add idempotent state/report migration and rollback support

**Files:**
- Create: `scripts/migrate_mbi_layout.py`
- Modify: `deploy.sh`
- Test: `tests/scripts/test_migrate_mbi_layout.py`

**Interfaces:**
- Consumes: old MTI/SNI SQLite/report paths and new profile runtime config.
- Produces: `MigrationResult`, verified backup, new databases/reports; repeat invocation is safe.

- [ ] **Step 1: Write migration tests for copy, validation and idempotency**

```python
def test_migration_preserves_checkpoint_incidents_runs_and_outbox(layout: LegacyLayout) -> None:
    result = migrate_layout(layout.source, layout.destination, layout.backup)
    assert result.profile("mti").checkpoint_after == result.profile("mti").checkpoint_before
    assert result.profile("sni").table_counts_after == result.profile("sni").table_counts_before

def test_migration_refuses_nonmatching_existing_destination(layout: LegacyLayout) -> None:
    _write_conflicting_destination(layout)
    with pytest.raises(MigrationError, match="destination already exists with different digest"):
        migrate_layout(layout.source, layout.destination, layout.backup)
```

- [ ] **Step 2: Run migration tests and confirm the command is absent**

Run: `uv run pytest tests/scripts/test_migrate_mbi_layout.py -q`  
Expected: FAIL because migration API does not exist.

- [ ] **Step 3: Implement copy-validate-switch without mutating legacy data**

```python
@dataclass(frozen=True, slots=True)
class ProfileMigrationResult:
    profile_id: str
    source_database: Path
    destination_database: Path
    checkpoint_before: int
    checkpoint_after: int
    table_counts_before: Mapping[str, int]
    table_counts_after: Mapping[str, int]
    digest: str
```

Use SQLite backup API into a `.migrating` destination, run integrity/schema/count/checkpoint/digest checks, close connections, then `os.replace`. Copy reports through staging and compare relative file count plus hashes. Never delete the old tree.

- [ ] **Step 4: Expose guarded deployment commands**

Add `deploy.sh migrate-layout` and `deploy.sh rollback-last-layout`. The first requires all old/new profile units inactive, creates a timestamped backup and atomically records its resolved path in `/var/lib/mbi/admin/last-layout-backup`. The rollback command reads that root-owned marker, resolves it beneath `/var/backups/mbi`, stops new units and restores exactly that backup.

- [ ] **Step 5: Run migration and deployment-focused tests**

Run: `uv run pytest tests/scripts/test_migrate_mbi_layout.py tests/deployment tests/operations -q`  
Expected: PASS.

- [ ] **Step 6: Commit migration support**

```bash
git add scripts/migrate_mbi_layout.py deploy.sh tests/scripts/test_migrate_mbi_layout.py tests/deployment tests/operations
git commit -m "feat: migrate profile state to mbi layout"
```

### Task 12: Rewrite the active handbook around the implemented architecture

**Files:**
- Modify: `README.md`
- Modify: `docs/README.md`
- Modify: `docs/architecture.md`
- Modify: `docs/design-principles.md`
- Modify: `docs/control-and-activation.md`
- Modify: `docs/operations-runbook.md`
- Modify: `docs/software-design-learning.md`
- Modify: `docs/incident-registry-spec.md`
- Delete: obsolete incident implementation plan after extracting durable knowledge
- Delete: obsolete Streamlit plan/spec
- Modify: `tests/docs/test_traceability.py`

**Interfaces:**
- Consumes: final paths, CLI, units, APIs and invariants from Tasks 1–11.
- Produces: one Vietnamese handbook that describes current implementation and production operation.

- [ ] **Step 1: Update docs traceability expectations first**

Add assertions for:

```python
REQUIRED_CURRENT_TERMS = (
    "MBI — MB Intelligence",
    "MTI — MB Threat Intelligence",
    "SNI — Service Intelligence",
    "/var/lib/mti-state.sqlite",
    "/var/lib/sni/sni-state.sqlite",
    "mbi-mti.timer",
    "mbi-sni.timer",
    'incidents.mode = "enforce"',
    "Admin Console",
)

FORBIDDEN_STALE_TERMS = (
    "mti_digest",
    "mti-digest.service",
    "mti-admin.service",
    "channel_profiles.json",
    "FilesystemCheckpointRepository",
    "Streamlit",
)
```

- [ ] **Step 2: Run docs tests and confirm stale documentation failures**

Run: `uv run pytest tests/docs/test_traceability.py -q`  
Expected: FAIL until all active documents use the new architecture.

- [ ] **Step 3: Rewrite ownership, flows and operational recipes**

Document:

- complete directory tree and dependency direction;
- profile discovery and self-contained bundle contract;
- analyzer/source/publisher extension through registry;
- SQLite/outbox transaction ordering;
- two deployment scopes;
- Admin API/control-plane boundary and secret policy;
- MTI/SNI schedules and state paths;
- migration, verification and rollback commands;
- recipes for profile, analyzer, stage, rule, prompt, config and systemd changes.

- [ ] **Step 4: Remove historical active artefacts and validate links**

Run: `uv run pytest tests/docs/test_traceability.py -q`  
Expected: PASS with no broken internal links or stale production claims.

- [ ] **Step 5: Commit the current-state handbook**

```bash
git add README.md docs tests/docs/test_traceability.py
git commit -m "docs: document profile-first mbi operations"
```

### Task 13: Run the single full local gate and prepare the release commit

**Files:**
- Modify only files required by failures caused by Tasks 1–12.

**Interfaces:**
- Consumes: complete implementation branch.
- Produces: locally releasable commit with clean graph/diff.

- [ ] **Step 1: Scan for forbidden platform coupling**

Run:

```bash
rg -n 'mti_digest|mti-digest|mti-admin|DEFAULT_PROFILES|channel_profiles\.json|profile_id == ["'"'](?:mti|sni)' mbi mbi_api scripts systemd deploy.sh pyproject.toml
```

Expected: no matches except migration input paths and explicit stale-term tests.

- [ ] **Step 2: Run the full test and quality gate once**

Run: `uv run pytest -q`  
Expected: PASS.

Run: `uv run python scripts/validate_quality.py`  
Expected: PASS for Ruff, mypy, architecture and repository checks.

Run: `npm --prefix ui/frontend run build`  
Expected: successful production bundle.

Run: `git diff --check`  
Expected: no output.

- [ ] **Step 3: Check graph impact before release**

Run: `node .gitnexus/run.cjs analyze` followed by `node .gitnexus/run.cjs detect-changes --scope compare --base-ref master --repo MTI` from the repository root.  
Expected: affected flows are limited to configuration, composition, CLI, deployment, Admin API/UI, incident projection, migration and docs; no unexplained HIGH/CRITICAL path remains.

- [ ] **Step 4: Commit only necessary gate fixes**

```bash
git add -u
git commit -m "fix: close mbi release gate findings"
```

Skip this commit when Step 2 required no changes.

### Task 14: Merge, migrate and verify production cutover

**Files:**
- Production checkout: `/home/user/SNI`
- Production state: old `/var/lib/mti-digest`, new paths from the spec
- Production units: old `mti-*`, new `mbi-*`

**Interfaces:**
- Consumes: reviewed branch with all local gates passing.
- Produces: live MBI platform with MTI/SNI independent and enforce active.

- [ ] **Step 1: Merge the reviewed branch and push production master**

```bash
git switch master
git tag mbi-pre-profile-cutover-20260906 master
git merge --ff-only codex/mbi-profile-first
git push production master
```

Expected: production remote accepts the exact reviewed commit.

- [ ] **Step 2: Capture pre-cutover evidence over SSH**

```bash
ssh user@qcom-msm8953
cd /home/user/SNI
git rev-parse HEAD
sudo systemctl list-units --all 'mti-*' 'mbi-*' --no-pager
sudo ./deploy.sh check
sudo ./deploy.sh inspect-db
```

Record old unit state, MTI/SNI checkpoints, table counts, outbox counts and latest successful run.

- [ ] **Step 3: Stop old activation and create backup**

```bash
sudo systemctl stop mti-digest.timer mti-digest.service mti-digest-realtime.service mti-admin.service
sudo ./deploy.sh backup
sudo ./deploy.sh migrate-layout
```

Expected: migration output reports matching checkpoint, table counts and digest for both profiles; old tree remains untouched.

- [ ] **Step 4: Deploy platform runtime and activate profiles independently**

```bash
sudo ./deploy.sh sync
sudo ./deploy.sh activate-profile mti
sudo ./deploy.sh activate-profile sni
sudo ./deploy.sh install-admin
```

Expected: `mbi-mti.timer`, `mbi-sni.timer` and `mbi-admin.service` are enabled/active; no old timer is enabled.

- [ ] **Step 5: Verify paths, config and schedules before sending**

```bash
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi status --profile mti
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi status --profile sni
sudo systemctl list-timers 'mbi-*' --all --no-pager
sudo ./deploy.sh inspect-db
```

Expected: exact database paths, `enforce`, schedules and zero conflicting runtime paths are reported.

- [ ] **Step 6: Probe and run one real batch for each profile**

```bash
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi probe-delivery --profile mti
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi probe-delivery --profile sni
sudo systemctl start mbi-mti.service
sudo systemctl start mbi-sni.service
```

Expected: both probes and batches exit 0; Telegram receives each report at the destination configured for that profile.

- [ ] **Step 7: Close the cutover with durable evidence**

```bash
sudo ./deploy.sh check
sudo ./deploy.sh inspect-db
sudo systemctl is-enabled mbi-mti.timer mbi-sni.timer mbi-admin.service
sudo systemctl is-active mbi-mti.timer mbi-sni.timer mbi-admin.service
sudo systemctl is-enabled mti-digest.timer mti-admin.service
sudo journalctl -u mbi-mti.service -u mbi-sni.service -u mbi-admin.service -n 200 --no-pager
```

Expected:

- new units enabled/active as appropriate;
- old units disabled or not found;
- latest run terminal status successful for both profiles;
- checkpoint advanced only after each accepted batch transaction;
- outbox has no pending/ambiguous row;
- Admin Console shows both profiles and cannot expose/edit secret values.

- [ ] **Step 8: Roll back only if a completion criterion fails**

```bash
sudo systemctl stop 'mbi-*'
sudo ./deploy.sh rollback-last-layout
git revert --no-commit mbi-pre-profile-cutover-20260906..master
git commit -m "revert: roll back mbi profile-first cutover"
git push production master
```

`rollback-last-layout` must print the resolved backup path it restored and refuse paths outside `/var/backups/mbi`. After rollback, run `sudo ./deploy.sh check` and confirm the old timers/state before declaring recovery complete.

---

## Definition of Done

- All fourteen tasks are committed in dependency order.
- No platform code path defaults to or branches on MTI/SNI.
- No deployment code path depends on Codex.
- Profile discovery has one source of truth and no JSON catalog.
- MTI/SNI bundles are self-contained and use exact approved schedules/paths.
- Incident enforce behavior and authoritative-source exceptions pass focused tests.
- Admin Console centrally manages every profile but never secret values.
- Full Python quality gate and React build pass once before release.
- Production migration preserves checkpoints/history and leaves a verified rollback backup.
- Two profile timers, two real batches and Admin Console are verified on production.
