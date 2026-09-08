# Task 2 report — Compose monitoring summaries from profile contracts

## Changes

- Added the pure `SummaryContract`, loaded from profile `synthesis.schema.json` metadata.
- Added profile-owned `x-mbi-summary` metadata and required `summary_components` output fields for MTI and SNI.
- Monitoring synthesis deterministically composes `Finding.summary`; the analyst free-text `summary` is ignored for profile schemas.
- Updated only Monitoring synthesis prompts to require Vietnamese components, explicit subjects, and `chưa xác nhận` for unsupported facts.

## Verification

```text
python -m pytest tests/application/test_summary_contract.py tests/test_validation.py -q
39 passed in 0.18s

python -m pytest tests/application/test_analysis_pipeline.py tests/test_configuration.py -q
34 passed in 0.32s

python -m compileall -q mbi
```

## Concerns

- The generic legacy schema intentionally remains compatible with free-text summaries for existing non-profile tests; active MTI/SNI Monitoring profiles use the new contract.
- No AI operational report prompt, template, route, scheduling, batch configuration, extraction schema, or SNI rules were modified.
