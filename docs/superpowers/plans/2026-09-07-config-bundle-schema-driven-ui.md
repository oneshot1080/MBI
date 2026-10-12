# Config Bundle Schema-Driven UI Implementation Plan

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Render every editable TOML file in the profile configuration bundle as a typed, documented UI form instead of a raw textarea.

**Architecture:** Keep TOML as the persisted source of truth. The existing `ui/_lib/config_bundle.py` becomes the central schema/metadata source: it already parses values, reads `@doc`, and preserves comments while updating parameters. The API exposes a safe field schema and accepts typed parameter updates; React renders controls from that schema and never asks an operator to construct TOML or JSON.

**Tech Stack:** Python 3.12+, Starlette, `tomllib`, existing TOML update helper, React + TypeScript, Tailwind CSS, Vite, pytest, Ruff.

**Spec:** This plan is the implementation specification and must be kept with the code under `docs/superpowers/plans/`.

## Global Constraints

- TOML remains the persisted configuration format and existing comments/`@doc` annotations must survive UI updates.
- The backend remains the validation boundary; frontend validation is for usability only.
- Secrets remain environment-managed; the web UI must never reveal or edit secret values.
- Normal configuration editing must not require raw TOML, JSON, or knowledge of internal key names.
- Profile-specific options must be generated from the active profile and registered components; do not show MTI-only fields in SNI.
- Keep the current raw API compatibility path for scripted/admin maintenance, but the normal Config UI must use typed parameters.

---

### Task 1: Define the central configuration field schema

**Files:**
- Modify: `ui/_lib/config_bundle.py` (`TomlParamDoc`, `parse_toml_doc`, `get_bundle_file_doc`)
- Test: `tests/ui/test_lib.py`

**Interfaces:**
- Consumes: existing `BUNDLE_DOCS`, `parse_toml_doc`, `format_toml_value`, and `update_toml_parameters`.
- Produces: `TomlParamDoc` fields `control_type`, `required`, and `options`, plus a serializable field descriptor used by the API.

- [ ] **Step 1: Add explicit control metadata for supported config keys.**

  Add one central mapping in `ui/_lib/config_bundle.py` for the known choices and requiredness:

  ```python
  CONFIG_FIELD_SCHEMA = {
      "service.mode": {"control_type": "select", "options": ["triggered", "realtime"], "required": True},
      "service.trigger.schedule_type": {"control_type": "select", "options": ["structured"], "required": True},
      "service.realtime.dispatch_policy": {"control_type": "select", "options": ["micro_batch"], "required": True},
      "service.trigger.every_minutes": {"control_type": "integer", "required": True},
      "service.realtime.micro_batch_interval_minutes": {"control_type": "integer", "required": True},
      "service.active_days": {"control_type": "string_list", "required": True},
  }
  ```

  For every key returned by `BUNDLE_DOCS[*].parameters` that is not listed explicitly above, use its parsed Python value type to select a safe inferred control (`boolean`, `integer`, `number`, `string`, or `string_list`). Do not invent dropdown options for inferred fields.

- [ ] **Step 2: Enrich parsed parameters without changing TOML output.**

  Extend `TomlParamDoc` with `control_type: str`, `required: bool`, and `options: tuple[str, ...]`. Derive the display label from the TOML key, preserve the existing `doc` text, and keep the original `value`, `value_type`, and `raw_value` behavior.

- [ ] **Step 3: Add a serializable schema helper.**

  Add `serialize_toml_doc(doc: TomlDocStructure) -> dict[str, Any]` returning:

  ```python
  {
      "title": "...",
      "summary": "...",
      "parameters": [
          {
              "key": "service.mode",
              "label": "Chế độ dịch vụ",
              "description": "...",
              "value": "triggered",
              "control_type": "select",
              "required": True,
              "options": ["triggered", "realtime"],
          }
      ],
  }
  ```

- [ ] **Step 4: Test schema inference and preservation.**

  Add tests proving `service.mode` is a required select, `service.active_days` is a list editor, an unknown scalar is still editable, and `update_toml_parameters` preserves `@doc` comments and parses back through `tomllib`.

- [ ] **Step 5: Run the focused tests.**

  Run: `uv run pytest -q tests/ui/test_lib.py`

  Expected: all tests pass.

- [ ] **Step 6: Commit the schema unit.**

  ```bash
  git add ui/_lib/config_bundle.py tests/ui/test_lib.py
  git commit -m "feat: define typed config field schema"
  ```

### Task 2: Expose typed bundle parameters through the API

**Files:**
- Modify: `mbi_api/routes/config.py`
- Modify: `ui/frontend/src/types.ts`
- Modify: `ui/frontend/src/api.ts`
- Test: `tests/api/test_mbi_api.py`

**Interfaces:**
- Consumes: `parse_toml_doc`, `serialize_toml_doc`, and `update_toml_parameters` from Task 1.
- Produces: each config file response includes `form_schema`; `PUT /api/profiles/{profile_id}/config` accepts `parameters`.

- [ ] **Step 1: Add `form_schema` to `GET /api/profiles/{profile_id}/config`.**

  For every TOML file, return the existing fields plus:

  ```json
  {
    "form_schema": {
      "title": "...",
      "summary": "...",
      "parameters": [
        {"key": "service.mode", "label": "...", "description": "...", "value": "triggered", "control_type": "select", "required": true, "options": ["triggered", "realtime"]}
      ]
    }
  }
  ```

  For non-TOML files, return an empty parameter list. For `components.toml`, retain the existing `component_values`/`component_options` response until the generic renderer replaces it.

- [ ] **Step 2: Add typed parameter update handling.**

  When the request contains `filename` and `parameters`, read the current file, validate that every key belongs to the file schema, validate option membership and primitive types, then call `update_toml_parameters`. Keep the existing `content` branch for compatibility, but do not use it from the new Config UI.

- [ ] **Step 3: Revalidate the staged profile after conversion.**

  Continue using `ProfileConfigTransaction.commit`; this keeps the application loader as the final authority for cross-field validation and deployment-state handling.

- [ ] **Step 4: Update TypeScript contracts and API helper.**

  Add `ConfigParameter`, `ConfigFormSchema`, and `parameters` to `ProfileConfigFile`. Extend `api.updateProfileConfig` with `parameters?: Record<string, unknown>`.

- [ ] **Step 5: Add API regression tests.**

  Test that `service.toml`, `runtime.toml`, `pipeline.toml`, and `providers.toml` all expose parameters; test a typed `service.mode` update; test an invalid enum and unknown parameter return HTTP 400; test the generated TOML retains its documentation comments.

- [ ] **Step 6: Run backend checks.**

  Run: `uv run ruff check mbi_api/routes/config.py ui/_lib/config_bundle.py tests/api/test_mbi_api.py tests/ui/test_lib.py && uv run pytest -q tests/api/test_mbi_api.py tests/ui/test_lib.py`

  Expected: zero Ruff errors and zero test failures.

- [ ] **Step 7: Commit the API unit.**

  ```bash
  git add mbi_api/routes/config.py ui/frontend/src/types.ts ui/frontend/src/api.ts tests/api/test_mbi_api.py
  git commit -m "feat: expose typed profile configuration parameters"
  ```

### Task 3: Replace ConfigPage raw editing with a generic form renderer

**Files:**
- Create: `ui/frontend/src/components/ConfigFieldEditor.tsx`
- Modify: `ui/frontend/src/pages/ConfigPage.tsx`
- Modify: `ui/frontend/src/index.css` only if list-editor styling cannot be expressed with existing classes
- Test: `ui/frontend` production build

**Interfaces:**
- Consumes: `ProfileConfigFile.form_schema` and `api.updateProfileConfig(..., { filename, parameters })` from Task 2.
- Produces: a reusable editor that renders every field type and returns typed values without exposing TOML/JSON to the operator.

- [ ] **Step 1: Define the renderer props.**

  Implement:

  ```ts
  interface ConfigFieldEditorProps {
    schema: ConfigFormSchema;
    values: Record<string, unknown>;
    disabled: boolean;
    onChange: (key: string, value: unknown) => void;
  }
  ```

- [ ] **Step 2: Render the minimal native controls.**

  Map controls as follows:

  - `select` → native `<select>` with only schema options.
  - `boolean` → checkbox.
  - `integer`/`number` → numeric input.
  - `time` → native time input.
  - `string_list` → textarea with one value per line, converted to `string[]`.
  - `string` → text input or textarea based on the field value length.

  Every field shows its label, required marker, `@doc` description, and current validation error. Unknown/internal TOML syntax must not appear in the form.

- [ ] **Step 3: Make file selection load typed values.**

  Replace `configContent`/`componentValues` as the primary editing state with `parameterValues`. On file selection, initialize values from `form_schema.parameters`. Keep the existing metadata title and summary in the file header.

- [ ] **Step 4: Save parameters through the API.**

  Change `handleSaveConfig` to send `{ filename: selectedConfigFile, parameters: parameterValues }`. Show the existing pending/deployment message after the transaction returns.

- [ ] **Step 5: Make raw TOML non-editable in the normal path.**

  Remove the editable raw textarea from the Config bundle screen. If operational diagnostics still need it, show a read-only collapsible “Xem TOML sinh ra” block after the typed form; it must not be the save input.

- [ ] **Step 6: Build the frontend.**

  Run: `npm run build --prefix ui/frontend`

  Expected: TypeScript compilation and Vite build pass with no errors.

- [ ] **Step 7: Commit the frontend unit.**

  ```bash
  git add ui/frontend/src/components/ConfigFieldEditor.tsx ui/frontend/src/pages/ConfigPage.tsx ui/frontend/src/index.css ui/frontend/dist
  git commit -m "feat: render all config files as typed forms"
  ```

### Task 4: Cover profile-specific behavior and documentation

**Files:**
- Modify: `docs/architecture.md`
- Modify: `docs/operations-runbook.md`
- Modify: `docs/design-principles.md`
- Test: `tests/api/test_mbi_api.py`

**Interfaces:**
- Consumes: the API field schema and generic frontend renderer from Tasks 1–3.
- Produces: operator/developer documentation for extending config fields and using the UI.

- [ ] **Step 1: Document the configuration rendering pipeline.**

  Explain: TOML file → `parse_toml_doc` → API `form_schema` → `ConfigFieldEditor` → typed `parameters` → `update_toml_parameters` → transaction validation → pending deployment.

- [ ] **Step 2: Document how to add a new config key.**

  Specify the exact order: add the TOML key and `@doc`, add an explicit schema entry only when it needs a dropdown/requiredness/custom control, add a parser/API test, then build and deploy. Values that only need inferred scalar controls require no frontend change.

- [ ] **Step 3: Document profile isolation.**

  State that options are generated for the active profile and component registry; a field or option must not be copied from MTI to SNI without being present in that profile's TOML/schema.

- [ ] **Step 4: Add an operator acceptance checklist.**

  Include: select each TOML file, confirm title/summary/field help, edit one scalar/list/enum, save, confirm pending deployment, reload, and verify the runtime validator accepts or rejects the value.

- [ ] **Step 5: Run documentation traceability tests.**

  Run: `uv run pytest -q tests/docs/test_traceability.py tests/api/test_mbi_api.py -k 'config or profile'`

- [ ] **Step 6: Commit documentation.**

  ```bash
  git add docs/architecture.md docs/operations-runbook.md docs/design-principles.md tests/api/test_mbi_api.py
  git commit -m "docs: document schema-driven configuration editing"
  ```

### Task 5: Final verification and production deployment

**Files:**
- No source changes; verify the commits from Tasks 1–4.

**Interfaces:**
- Consumes: the complete schema/API/UI implementation.
- Produces: a verified production deployment with rollback evidence.

- [ ] **Step 1: Run the focused regression suite.**

  ```bash
  uv run ruff check mbi_api ui/_lib tests/api tests/ui
  uv run pytest -q tests/api/test_mbi_api.py tests/ui/test_lib.py tests/docs/test_traceability.py
  npm run build --prefix ui/frontend
  git diff --check
  ```

- [ ] **Step 2: Run GitNexus change analysis before the deployment commit.**

  ```bash
  gitnexus detect-changes --scope all --repo MTI
  ```

  Review changed API/config/frontend flows; unresolved `UNKNOWN` risk must be checked with text search before proceeding.

- [ ] **Step 3: Push the tested master candidate.**

  ```bash
  git push production HEAD:master
  ```

  The remote CI/CD hook must finish profile validation, deployment-plan compilation, SQLite readiness, and service installation successfully.

- [ ] **Step 4: Verify production.**

  ```bash
  ssh user@qcom-msm8953 "curl -fsS http://100.110.249.41:8501/health"
  ssh user@qcom-msm8953 "curl -fsS http://100.110.249.41:8501/api/profiles/mti/config"
  ssh user@qcom-msm8953 "systemctl is-active mbi-admin.service mbi-mti.timer mbi-sni.timer"
  ```

  Confirm the response includes `form_schema` for every TOML file and the frontend asset contains the generic field editor.

- [ ] **Step 5: Perform one safe UI smoke test.**

  Open the config tab, select `service.toml`, change a non-production-impacting value only if an approved test value exists, save, verify `deployment_state: pending`, then restore the original value through the same form. Do not edit secrets or trigger a digest as part of this smoke test.

- [ ] **Step 6: Record the deployment commit and result.**

  Add the commit hash, health response, active units, and any unrelated systemd warnings to the deployment handoff. Do not claim completion if the API or active-unit checks fail.

## Scope Decisions

- Included: all TOML files returned by `/api/profiles/{profile_id}/config`, typed scalar/list/enum editing, profile-specific option lists, documentation, validation, and deployment verification.
- Excluded: editing environment secrets, adding a database-backed configuration system, changing the runtime loader's domain model, and replacing TOML as the persisted format.
- Compatibility: existing raw `content` API requests remain accepted for maintenance scripts; the normal web UI stops using them for configuration saves.

## Self-review

- The components-only limitation is covered by Tasks 1–3: components keeps dynamic registry options, while every other TOML file receives the same schema path.
- Required/optional fields are covered by explicit schema metadata and displayed by the generic editor.
- `@doc` is preserved as field help and tested after updates.
- Backend validation remains authoritative through `ProfileConfigTransaction` and the application loader.
- Profile isolation is documented and tested by requesting both MTI and SNI schemas.
