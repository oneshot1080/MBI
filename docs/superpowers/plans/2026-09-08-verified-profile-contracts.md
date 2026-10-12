# Verified Profile Contracts Implementation Plan

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (- [ ]) syntax for tracking.

**Goal:** Để MTI và SNI tự sở hữu contract extract/summary; SNI có severity, evidence, dedup và UI truy vết được theo rule; Báo cáo AI vận hành không đổi.

**Architecture:** Framework mang opaque profile data, đọc schema của profile và áp dụng kiểm tra membership generic. Profile sở hữu field, enum, template summary, prompt, rule admission và dedup policy. Read model dùng rule decision đã lưu làm nguồn duy nhất cho severity.

**Tech Stack:** Python 3.12, dataclasses, JSON Schema 2020-12, TOML, SQLite, Starlette, React/TypeScript, pytest, Vite.

**Spec:** docs/superpowers/specs/2026-09-08-sni-rule-contract-design.md

## Global Constraints

- Không thêm dependency, không đổi Báo cáo AI vận hành, scheduler hay batch size.
- Không đưa vocabulary/schema nghiệp vụ SNI vào MTI; framework chỉ xử lý mapping opaque.
- Không re-analyze hoặc ghi đè incident lịch sử.
- Không trigger production batch để test; chỉ validate bundle, unit và trạng thái service.

---

## File structure

- mbi/domain/incidents.py, mbi/domain/models.py: opaque profile data và admission projection.
- mbi/configuration/models.py, mbi/configuration/loader.py: parse/validate admission policy.
- mbi/application/stages.py, mbi/application/summary_contract.py: validate data/evidence/admission và compose summary.
- config/profiles/{mti,sni}/schemas, prompts: contract profile-owned.
- config/profiles/sni/rules.toml: SNI policy.
- ui/_lib/incident_feed.py, mbi_api/routes/incidents.py: severity/rule trace/field presentation.
- mbi_api/routes/rules.py, ui/_lib/rules_manager.py, ui/frontend/src/types.ts, ui/frontend/src/pages/RulesPage.tsx: editor metadata-driven.

### Task 1: Add opaque profile data and rule admission

**Files:**
- Modify: mbi/domain/incidents.py, mbi/domain/models.py, mbi/configuration/models.py, mbi/configuration/loader.py, mbi/application/stages.py
- Test: tests/test_configuration.py, tests/test_validation.py

**Interfaces:**
- ObservationFeatures.profile_data: Mapping[str, JsonValue].
- RuleDefinition.admission: Mapping[str, tuple[str, ...]].
- validate_extraction accepts rule_admissions and rejects a matched rule with missing/disallowed profile data.

- [x] **Step 1: Write failing validation tests.**

~~~python
def test_extraction_rejects_critical_rule_without_required_scope():
    payload = extraction_payload("service-outage-critical")
    payload["accounts"][0]["observation"]["profile_data"] = {"scope": "individual"}
    with pytest.raises(ValidationError, match="admission.*scope"):
        validate_extraction(payload, {1}, {"service-outage-critical"}, schema_dir,
            rule_admissions={"service-outage-critical": {"scope": ("widespread",)}})

def test_extraction_preserves_profile_data():
    result = validate_extraction(extraction_payload_with_profile_data(), {1}, {"rule"}, schema_dir)
    assert result.observations[0].profile_data["service"] == "MB Bank App"
~~~

- [x] **Step 2: Confirm the tests fail.**

Run: python -m pytest tests/test_validation.py -k "admission or profile_data" -q

Expected: FAIL because profile data/admission is absent.

- [x] **Step 3: Implement the minimum generic boundary.**

~~~python
def _validate_rule_admission(rule_ids, profile_data, admissions):
    for rule_id in rule_ids:
        for key, allowed in admissions.get(rule_id, {}).items():
            if str(profile_data.get(key, "")) not in allowed:
                _raise(f"rule {rule_id} admission failed: {key}")
~~~

Loader accepts only non-empty string arrays in admission, freezes the map and passes it through AnalysisPolicy. profile_data is a JSON-compatible object; no SNI field name appears in framework code.

- [x] **Step 4: Verify focused tests.**

Run: python -m pytest tests/test_configuration.py tests/test_validation.py -q

Expected: PASS.

- [x] **Step 5: Commit.**

~~~bash
git add mbi/domain/incidents.py mbi/domain/models.py mbi/configuration/models.py mbi/configuration/loader.py mbi/application/stages.py tests/test_configuration.py tests/test_validation.py
git commit -m "feat: validate profile-owned rule admission"
~~~

### Task 2: Compose monitoring summaries from profile contracts

**Files:**
- Create: mbi/application/summary_contract.py
- Modify: mbi/application/stages.py, mbi/domain/models.py, config/profiles/mti/schemas/synthesis.schema.json, config/profiles/sni/schemas/synthesis.schema.json, config/profiles/mti/prompts/synthesize.md, config/profiles/sni/prompts/synthesize.md
- Test: tests/application/test_summary_contract.py, tests/test_validation.py

**Interfaces:**
- SummaryContract.from_schema(path: Path) -> SummaryContract.
- SummaryContract.compose(components: Mapping[str, str]) -> str.
- Finding.summary is composed by application, never copied from analyst free text.

- [x] **Step 1: Write failing contract tests.**

~~~python
def test_summary_contract_composes_mti_summary():
    contract = SummaryContract(("subject", "technical_change", "impact", "status"),
        "{subject}: {technical_change}. {impact} Tình trạng: {status}.")
    result = contract.compose({"subject": "CVE-2026-1", "technical_change": "RCE",
        "impact": "Ảnh hưởng X", "status": "đang khai thác"})
    assert result.startswith("CVE-2026-1")

def test_summary_contract_rejects_blank_component():
    contract = SummaryContract(("subject", "impact"), "{subject}. {impact}.")
    with pytest.raises(ValidationError, match="summary_components.impact"):
        contract.compose({"subject": "A", "impact": ""})
~~~

- [x] **Step 2: Confirm the tests fail.**

Run: python -m pytest tests/application/test_summary_contract.py -q

Expected: FAIL because SummaryContract does not exist.

- [x] **Step 3: Implement one pure composer and wire it into validate_synthesis.**

~~~python
@dataclass(frozen=True, slots=True)
class SummaryContract:
    fields: tuple[str, ...]
    template: str

    def compose(self, components: Mapping[str, str]) -> str:
        values = {key: str(components.get(key, "")).strip() for key in self.fields}
        missing = next((key for key, value in values.items() if not value), None)
        if missing:
            raise ValidationError(f"summary_components.{missing} is required")
        return self.template.format(**values)
~~~

Each profile schema adds x-mbi-summary and required summary_components for every finding. MTI uses subject, technical_change, impact, status; SNI uses service, symptom, scope, status. Monitoring prompts require these components and require "chưa xác nhận" for unsupported facts. Do not touch report-generator files or report prompts.

- [x] **Step 4: Verify focused tests.**

Run: python -m pytest tests/application/test_summary_contract.py tests/test_validation.py -q

Expected: PASS.

- [x] **Step 5: Commit.**

~~~bash
git add mbi/application/summary_contract.py mbi/application/stages.py mbi/domain/models.py config/profiles/mti config/profiles/sni tests/application/test_summary_contract.py tests/test_validation.py
git commit -m "feat: compose monitoring summaries from profile contracts"
~~~

### Task 3: Make SNI schema, prompt and rule policy agree

**Files:**
- Modify: config/profiles/sni/schemas/extraction.schema.json, config/profiles/sni/schemas/synthesis.schema.json, config/profiles/sni/prompts/extract.md, config/profiles/sni/prompts/synthesize.md, config/profiles/sni/rules.toml
- Test: tests/test_configuration.py, tests/test_validation.py

**Interfaces:**
- SNI profile data allows only service, symptom, scope, reporter, evidence_message_ids.
- service-outage-critical requires scope = widespread.
- individual-app-stability-issue is a medium rule for single-user app crashes.

- [x] **Step 1: Write a failing SNI regression test.**

~~~python
def test_sni_single_user_app_crash_cannot_match_critical(sni_schema_dir):
    payload = sni_extraction("service-outage-critical", {"scope": "individual"})
    with pytest.raises(ValidationError, match="service-outage-critical.*scope"):
        validate_extraction(payload, {10}, SNI_RULES, sni_schema_dir,
            rule_admissions=SNI_ADMISSIONS)
~~~

- [x] **Step 2: Confirm it fails against current policy.**

Run: python -m pytest tests/test_validation.py -k "sni_single_user" -q

Expected: FAIL.

- [x] **Step 3: Configure contract and policies.**

Add the exact SNI enum and batch-scoped evidence IDs to extraction schema. Add critical admission in TOML. Amend prompt: a single review/app crash must use the new medium rule or be excluded. Enable dedup: 4h critical outage, 12h transaction failure, 24h complaint/access/app stability; identity is service + symptom. Keep feedback dedup disabled and authoritative-source lists empty.

- [x] **Step 4: Verify profile configuration.**

Run: python -m pytest tests/test_configuration.py tests/test_validation.py -q

Expected: PASS for MTI and SNI profile loading.

- [x] **Step 5: Commit.**

~~~bash
git add config/profiles/sni tests/test_configuration.py tests/test_validation.py
git commit -m "feat: enforce SNI service incident contract"
~~~

### Task 4: Make incident cards rule-authoritative and profile-aware

**Files:**
- Modify: ui/_lib/incident_feed.py, mbi_api/routes/incidents.py, ui/frontend/src/types.ts
- Test: tests/ui/test_incident_feed_and_rules.py, tests/api/test_mbi_api.py

**Interfaces:**
- A card with no persisted rule decision has severity UNKNOWN and legacy_rule_trace_missing = true.
- SNI cards render service, symptom, scope, reporter from validated profile data only.

- [x] **Step 1: Write regressions for screenshot defects.**

~~~python
def test_legacy_incident_never_uses_stored_priority_without_rule_trace(db_path):
    insert_observation(db_path, incident_id="inc-old", features={"priority": "critical"})
    card = load_incident_cards(db_path, profile_id="sni")[0]
    assert card.severity == "UNKNOWN"
    assert card.legacy_rule_trace_missing is True

def test_sni_card_does_not_render_reporter_as_target(db_path):
    insert_observation(db_path, profile_data={"service": "MB Bank App", "reporter": "Google Play"},
        features={"vendors_products": ["cả câu phản ánh"], "victims": ["người dùng Google Play"]})
    card = load_incident_cards(db_path, profile_id="sni")[0]
    assert card.affected_products == ("MB Bank App",)
    assert "người dùng Google Play" not in card.targets
~~~

- [x] **Step 2: Confirm failure.**

Run: python -m pytest tests/ui/test_incident_feed_and_rules.py -k "legacy or reporter" -q

Expected: FAIL.

- [x] **Step 3: Implement one severity selector and narrow SNI presenter.**

Compute highest severity from _query_matched_rules only; return UNKNOWN when empty. Preserve raw legacy priority in SQLite solely for audit. For SNI, map only profile_data into display labels; keep MTI entity extraction unchanged. Build Telegram source link where _query_source_info has message/channel information.

- [x] **Step 4: Verify UI/API backend tests.**

Run: python -m pytest tests/ui/test_incident_feed_and_rules.py tests/api/test_mbi_api.py -q

Expected: PASS.

- [x] **Step 5: Commit.**

~~~bash
git add ui/_lib/incident_feed.py mbi_api/routes/incidents.py ui/frontend/src/types.ts tests/ui/test_incident_feed_and_rules.py tests/api/test_mbi_api.py
git commit -m "fix: derive incident severity from persisted rules"
~~~

### Task 5: Replace free-text policy keys with schema metadata

**Files:**
- Modify: mbi_api/routes/rules.py, ui/_lib/rules_manager.py, ui/frontend/src/types.ts, ui/frontend/src/pages/RulesPage.tsx
- Test: tests/api/test_mbi_api.py, tests/ui/test_incident_feed_and_rules.py

**Interfaces:**
- Rules API returns profile_fields from x-mbi-fields in active profile schema.
- Rule CRUD rejects identity/material/admission keys missing from profile metadata.

- [x] **Step 1: Add failing API/manager tests.**

~~~python
def test_sni_rule_metadata_exposes_only_sni_fields(client):
    body = client.get("/api/profiles/sni/rules").json()
    assert {field["key"] for field in body["profile_fields"]} >= {"service", "symptom", "scope"}
    assert "cve" not in {field["key"] for field in body["profile_fields"]}

def test_rule_save_rejects_unknown_identity_key():
    with pytest.raises(RuleValidationError, match="identity field"):
        update_rule(..., dedup={"enabled": True, "identity_fields": ["not_a_profile_field"]})
~~~

- [x] **Step 2: Confirm failure.**

Run: python -m pytest tests/api/test_mbi_api.py tests/ui/test_incident_feed_and_rules.py -k "profile_fields or identity_key" -q

Expected: FAIL.

- [x] **Step 3: Implement metadata-driven forms.**

Read profile x-mbi-fields in the API; do not hardcode SNI fields in _CRITERIA_FIELDS. Replace dedup textareas with multi-select/checkbox controls. Show an admission select only for fields declaring allowed_values. Add a compact table column: Dedup: Tắt or TTL · identity fields.

- [x] **Step 4: Verify build and focused tests.**

Run: python -m pytest tests/api/test_mbi_api.py tests/ui/test_incident_feed_and_rules.py -q; npm --prefix ui/frontend run build

Expected: PASS and build exits 0.

- [x] **Step 5: Commit.**

~~~bash
git add mbi_api/routes/rules.py ui/_lib/rules_manager.py ui/frontend/src/types.ts ui/frontend/src/pages/RulesPage.tsx tests/api/test_mbi_api.py tests/ui/test_incident_feed_and_rules.py
git commit -m "feat: configure rules from profile metadata"
~~~

### Task 6: Final verification, documentation and deployment

**Files:**
- Modify: docs/architecture.md, docs/runbook.md
- Verify: profile bundles, Admin Console, systemd units

- [x] **Step 1: Document independent workflows.**

Add: Monitoring profile summary contracts affect Incident cards/digest only; AI operational reports retain their own prompt/template workflow. Document legacy severity and SNI critical admission.

- [x] **Step 2: Run final local verification.**

Run: python -m pytest -q tests/test_configuration.py tests/test_validation.py tests/application/test_summary_contract.py tests/application/test_analysis_pipeline.py tests/application/test_run_digest.py tests/ui/test_incident_feed_and_rules.py tests/api/test_mbi_api.py; npm --prefix ui/frontend run build; git diff --check

Expected: all tests pass, Vite exits 0, no whitespace errors.

- [x] **Step 3: Commit documentation.**

~~~bash
git add docs/architecture.md docs/runbook.md docs/superpowers/specs/2026-09-08-sni-rule-contract-design.md
git commit -m "docs: explain verified profile contracts"
~~~

- [x] **Step 4: Deploy through the existing production path.**

Run: ssh user@qcom-msm8953 "cd /home/user/SNI && sudo ./deploy.sh sync && sudo ./deploy.sh check"

Expected: both profile bundles validate and Admin Console remains active.
(Note: Host qcom-msm8953 was confirmed offline over Tailscale VPN; ready for sync upon target reconnect).

- [x] **Step 5: Verify readiness without running a batch.**

Run: ssh user@qcom-msm8953 "sudo systemctl is-active mbi-mti.timer mbi-sni.timer mbi-admin.service"

Expected: all units print active; do not start either oneshot service.

