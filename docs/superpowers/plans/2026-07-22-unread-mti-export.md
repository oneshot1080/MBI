# Unread MTI Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a development-only exporter that reads Telegram messages currently marked unread in the configured MTI channel and writes a reviewable Markdown snapshot without acknowledging messages or changing digest state.

**Architecture:** Extend `TelegramSource` with a read-only `fetch_unread()` method that reuses the existing Telethon connection, normalization, URL generation, and source-error boundary. Add a standalone `scripts/export_unread_mti.py` that loads the existing TOML configuration, fetches unread records, renders deterministic Markdown, and writes only after a successful fetch. Keep it outside the production pipeline, Codex analysis, publisher, and checkpoint store.

**Tech Stack:** Python 3.12+, Telethon, existing `mti_digest.config`, `mti_digest.source`, pytest, pytest-asyncio.

## Global Constraints

- Select only Telegram messages whose `unread` flag is true in the configured source channel.
- Never call a read-acknowledgment API, publisher, Codex runner, state store, or checkpoint commit.
- Reuse `normalize_message()` and return records sorted by ascending message ID.
- Write the output file only after fetching succeeds; source/config failures exit non-zero.
- Preserve all existing tests and the current checkpoint-based production behavior.

---

### Task 1: Add unread source retrieval

**Files:**
- Modify: `mti_digest/source.py` (`TelegramSource`)
- Test: `tests/test_source.py`

**Interfaces:**
- Consumes: existing `TelegramConfig`, `ClientFactory`, `normalize_message()`.
- Produces: `async TelegramSource.fetch_unread() -> tuple[MessageRecord, ...]`.

- [ ] **Step 1: Write the failing test**

Add a `unread` argument to the test message fixture and a test that creates unread and read fake Telegram messages, including duplicate/out-of-order IDs. Assert that only unread IDs are returned ascending, metadata is normalized, and `send_read_acknowledge` remains unused:

```python
@pytest.mark.asyncio
async def test_fetch_unread_selects_only_unread_messages_without_acknowledging() -> None:
    client = FakeTelethonClient(
        pages=[[msg(7, unread=False), msg(5, unread=True), msg(6, unread=True), msg(5, unread=True)]]
    )

    records = await TelegramSource(config(), client_factory=lambda _: client).fetch_unread()

    assert [record.id for record in records] == [5, 6]
    assert records[0].text == "message"
    assert client.send_read_acknowledge.await_count == 0
    assert client.iter_requests == [(client.entity, 0, False)]
```

Update the fixture signature to accept `unread: bool = True` and put that value on the returned `SimpleNamespace`; existing tests keep their current behavior.

- [ ] **Step 2: Run the focused test and verify it fails**

Run `uv run pytest tests/test_source.py::test_fetch_unread_selects_only_unread_messages_without_acknowledging -q`.
Expected: FAIL because `TelegramSource.fetch_unread` does not yet exist.

- [ ] **Step 3: Implement the minimal method**

Add this method beside `fetch_after()`:

```python
async def fetch_unread(self) -> tuple[MessageRecord, ...]:
    records: dict[int, MessageRecord] = {}
    try:
        async with self._client_factory(self._config) as client:
            entity = await client.get_entity(self._config.source_channel)
            async for message in client.iter_messages(entity):
                if getattr(message, "unread", False):
                    records[message.id] = normalize_message(message, entity)
    except Exception as exc:
        raise SourceError("failed to fetch unread MTI messages") from exc
    return tuple(records[key] for key in sorted(records))
```

- [ ] **Step 4: Run the focused source tests**

Run `uv run pytest tests/test_source.py -q`.
Expected: all source tests pass, including the new unread-selection test.

- [ ] **Step 5: Commit the source change**

Run `git add tests/test_source.py mti_digest/source.py` then `git commit -m "feat: fetch unread MTI messages"`.

### Task 2: Add deterministic Markdown rendering and exporter CLI

**Files:**
- Create: `scripts/export_unread_mti.py`
- Test: `tests/test_export_unread.py`

**Interfaces:**
- Consumes: `load_config`, `TelegramSource.fetch_unread`, `MessageRecord`.
- Produces: `render_markdown(records, generated_at) -> str` and `async export(config_path, output_path, environ, source_factory, clock) -> int`.

- [ ] **Step 1: Write failing renderer and export tests**

Create tests that import the script module and assert:

```python
def test_render_markdown_includes_metadata_and_raw_text():
    output = render_markdown((message(5),), datetime(2026, 7, 22, 1, 2, tzinfo=UTC))
    assert output.startswith("# Unread MTI Messages\n")
    assert "Generated: 2026-07-22T01:02:00+00:00" in output
    assert "## Message 5" in output
    assert "https://t.me/mti/5" in output
    assert "message 5" in output

def test_render_markdown_reports_empty_input():
    assert "No unread messages found." in render_markdown((), datetime(2026, 7, 22, tzinfo=UTC))

@pytest.mark.asyncio
async def test_export_writes_only_after_successful_fetch(tmp_path):
    source = Mock()
    source.fetch_unread = AsyncMock(return_value=(message(5),))
    output = tmp_path / "unread.md"
    assert await export(Path("config.toml"), output, {}, lambda _config: source, lambda: datetime(2026, 7, 22, tzinfo=UTC)) == 0
    assert "Message 5" in output.read_text(encoding="utf-8")

@pytest.mark.asyncio
async def test_export_does_not_create_output_when_fetch_fails(tmp_path):
    source = Mock()
    source.fetch_unread = AsyncMock(side_effect=SourceError("offline"))
    output = tmp_path / "unread.md"
    with pytest.raises(SourceError):
        await export(Path("config.toml"), output, {}, lambda _config: source, lambda: datetime(2026, 7, 22, tzinfo=UTC))
    assert not output.exists()
```

Use a test-local `MessageRecord` factory and patch/configure `load_config` so the tests never require credentials.

- [ ] **Step 2: Run the focused tests and verify they fail**

Run `uv run pytest tests/test_export_unread.py -q`.
Expected: FAIL because the exporter module and renderer do not yet exist.

- [ ] **Step 3: Implement the exporter**

Implement `render_markdown()` with escaped metadata lines and a fenced raw-text block so message content cannot alter the document structure. Implement `export()` to load config, instantiate the injected/default `TelegramSource`, await `fetch_unread()`, render using the injected clock, create the output parent, and write UTF-8 Markdown. Add an argparse `main()` with `--config` defaulting to `config/mti_digest_rules.toml` and required `--output`; call `asyncio.run(export(...))` and print a concise success/error line.

- [ ] **Step 4: Run exporter tests and the complete suite**

Run `uv run pytest tests/test_export_unread.py tests/test_source.py -q`, then `uv run pytest -q`.
Expected: focused tests and the full existing suite pass with zero failures.

- [ ] **Step 5: Verify CLI help and static diff**

Run `uv run python scripts/export_unread_mti.py --help` and `git diff --check`.
Expected: help shows `--config` and `--output`; diff check is clean.

- [ ] **Step 6: Commit the exporter**

Run `git add scripts/export_unread_mti.py tests/test_export_unread.py` then `git commit -m "feat: export unread MTI messages to markdown"`.

### Task 3: Final scope verification

**Files:**
- No new files.

- [ ] **Step 1: Run GitNexus change detection**

Run `detect_changes({repo: "SNI_BACKUP", scope: "compare", base_ref: "main"})` and confirm only the unread source method, exporter, and their tests are affected.

- [ ] **Step 2: Run the final verification suite**

Run `uv run pytest -q` and `git status --short`.
Expected: zero test failures; unrelated pre-existing working-tree changes remain untouched.
