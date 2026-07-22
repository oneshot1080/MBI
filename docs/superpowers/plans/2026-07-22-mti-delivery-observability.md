# MTI Delivery Observability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make failed Telegram delivery safe to diagnose and provide a manual end-to-end delivery probe that never advances the MTI source checkpoint.

**Architecture:** Extend the existing pipeline lifecycle manifest with a sanitized diagnostic, retain domain error categories at the CLI boundary, and construct document uploads with explicit multipart form data. Add a manual `probe-delivery` CLI action that uses the configured publisher directly and has no `StateStore` or `TelegramSource` dependency.

**Tech Stack:** Python 3.12+, aiohttp, pytest, jsonschema, systemd deployment through `deploy.sh`.

## Global Constraints

- Never emit `MTI_BOT_TOKEN`, `MTI_API_HASH`, Telegram session data, source message text, or Codex prompts/outputs in diagnostics.
- The probe command must not read or write `/var/lib/mti-digest/state.json` and is never invoked by `deploy.sh sync` or the systemd timer.
- Preserve at-least-once processing: a failed document upload must not commit the checkpoint.
- Run GitNexus impact analysis before editing existing Python symbols and `detect_changes` before every commit.
- Production timer remains disabled until a successful manual `probe-delivery` invocation is observed.

---

### Task 1: Safe lifecycle diagnostics

**Files:**
- Modify: `mti_digest/models.py:100-117`
- Modify: `mti_digest/state.py:140-169`
- Modify: `mti_digest/pipeline.py:74-158`
- Modify: `mti_digest/cli.py:128-138`
- Test: `tests/test_pipeline.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `DigestPipeline.run()` exception path and `RunManifest` persistence.
- Produces: `RunManifest.error_detail: str | None`, a bounded diagnostic that excludes configured Telegram secrets.

- [ ] **Step 1: Write failing tests**

```python
async def test_internal_pipeline_failure_records_safe_error_detail(deps):
    deps.publisher.send_document.side_effect = TypeError("token=123456:secret")

    with pytest.raises(DigestError, match="TypeError"):
        await deps.pipeline.run()

    manifest = deps.state.latest_manifest()
    assert manifest.error_category == "internal"
    assert manifest.error_detail == "TypeError"
    assert "123456:secret" not in manifest.error_detail
```

- [ ] **Step 2: Run the new test and confirm it fails**

Run: `uv run pytest tests/test_pipeline.py -k safe_error_detail -q`

Expected: FAIL because `RunManifest` has no `error_detail` field.

- [ ] **Step 3: Implement minimal safe detail propagation**

```python
def _safe_error_detail(error: Exception) -> str:
    return type(error).__name__
```

Pass this value into the lifecycle manifest only on failure; include it in the `status` output without rendering exception messages.

- [ ] **Step 4: Verify regression tests**

Run: `uv run pytest tests/test_pipeline.py tests/test_cli.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the task**

```text
git add mti_digest/models.py mti_digest/state.py mti_digest/pipeline.py mti_digest/cli.py tests/test_pipeline.py tests/test_cli.py
git commit -m "feat: record safe MTI pipeline diagnostics"
```

### Task 2: Explicit multipart document payload

**Files:**
- Modify: `mti_digest/publisher.py:60-105`
- Test: `tests/test_publisher.py`

**Interfaces:**
- Consumes: `RenderedReport`, `markdown_path`, and `TelegramConfig.destination_chat`.
- Produces: an `aiohttp.FormData` request body containing `chat_id`, `caption`, and `document` with filename `markdown_path.name`.

- [ ] **Step 1: Write a failing multipart construction test**

```python
async def test_document_uses_explicit_multipart_form(tmp_path):
    http = FakeBotApi([ok_message(102)])
    await TelegramPublisher(config(), http=http).send_document(report(), report_path(tmp_path))

    payload = http.calls[0].kwargs["data"]
    assert isinstance(payload, aiohttp.FormData)
    assert payload.is_multipart
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `uv run pytest tests/test_publisher.py -k explicit_multipart -q`

Expected: FAIL because the current body is a dictionary.

- [ ] **Step 3: Implement explicit form data**

```python
form = aiohttp.FormData()
form.add_field("chat_id", str(self._config.destination_chat))
form.add_field("caption", f"MTI Digest run: {report.run_id}")
form.add_field("document", markdown_path.open("rb"), filename=markdown_path.name, content_type="text/markdown")
return form
```

Keep the existing close-in-finally behavior and convert `TypeError` or `ValueError` from request construction into a secret-free `DeliveryError`.

- [ ] **Step 4: Verify publisher tests**

Run: `uv run pytest tests/test_publisher.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the task**

```text
git add mti_digest/publisher.py tests/test_publisher.py
git commit -m "fix: build MTI document uploads as multipart"
```

### Task 3: Manual delivery probe

**Files:**
- Modify: `mti_digest/cli.py:73-109,112-125,256-276`
- Modify: `docs/RUNBOOK.md`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: loaded `AppConfig` and `TelegramPublisher`.
- Produces: `mti-digest probe-delivery --config <path>` with a summary and Markdown attachment; returns `EXIT_OK` only after both Telegram calls succeed.

- [ ] **Step 1: Write failing CLI tests**

```python
def test_probe_delivery_does_not_create_or_mutate_state(tmp_path, deps):
    result = main(["probe-delivery", "--config", str(config_path)], deps)

    assert result == EXIT_OK
    assert not (tmp_path / "state.json").exists()
    assert deps.publisher_calls == ["send_summary", "send_document"]
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `uv run pytest tests/test_cli.py -k probe_delivery -q`

Expected: FAIL because `probe-delivery` is not a parser command.

- [ ] **Step 3: Implement the isolated probe action**

```python
async def _probe_delivery(config: AppConfig) -> None:
    report = RenderedReport(
        summary="MTI delivery probe: summary and attachment transport check.",
        markdown="# MTI Delivery Probe\n\nThis message does not process source content.\n",
        filename="mti-delivery-probe.md",
        run_id="probe",
    )
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
        publisher = TelegramPublisher(config.telegram, http=http, delivery=config.delivery)
        await publisher.send_summary(report)
        await publisher.send_document(report, _temporary_probe_markdown(report))
```

Ensure the temporary attachment is removed after upload and the action never instantiates `StateStore` or `TelegramSource`.

- [ ] **Step 4: Update runbook and verify CLI tests**

Run: `uv run pytest tests/test_cli.py -q`

Expected: PASS.

Document the manual production command:

```sh
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex MTI_STATE_DIR=/var/lib/mti-digest MTI_REPORT_DIR=/var/lib/mti-digest/reports /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest probe-delivery --config /var/lib/mti-digest/runtime/config/mti_digest_rules.toml
```

- [ ] **Step 5: Commit the task**

```text
git add mti_digest/cli.py docs/RUNBOOK.md tests/test_cli.py
git commit -m "feat: add manual MTI delivery probe"
```

### Task 4: Integrated verification and controlled production recovery

**Files:**
- Verify: `tests/test_pipeline.py`, `tests/test_publisher.py`, `tests/test_cli.py`, `tests/test_acceptance.py`
- Verify: `scripts/check_production_readiness.py`

**Interfaces:**
- Consumes: completed Tasks 1-3 and production deployment hook.
- Produces: evidence that the probe does not change the checkpoint and that the timer is only re-enabled after both probe messages are delivered.

- [ ] **Step 1: Run the full test suite**

Run: `uv run pytest -q -k "not test_repository_contains_only_new_runtime"`

Expected: PASS; the excluded test is currently incompatible with the explicit user requirement to retain `.env`.

- [ ] **Step 2: Inspect changes before final commit**

Run: `git diff --check` and GitNexus `detect_changes(scope="all")`.

Expected: only delivery observability, multipart, CLI probe, tests, and runbook paths are affected.

- [ ] **Step 3: Deploy and run the manual probe**

Run: push `master` to `production`, then execute the documented `probe-delivery` command as `mti-digest`.

Expected: one labelled probe summary and one `mti-delivery-probe.md` attachment arrive; `state.json` retains checkpoint `192329`.

- [ ] **Step 4: Re-enable normal scheduling only after the probe succeeds**

Run:

```sh
sudo systemctl enable --now mti-digest.timer
sudo systemctl reset-failed mti-digest.service
```

Expected: timer is active; the next normal run processes the pending source message and advances the checkpoint only after summary and document delivery both succeed.
