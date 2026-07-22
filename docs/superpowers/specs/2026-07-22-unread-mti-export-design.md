# Unread MTI Export Design

## Goal

Provide a development-only command that reads every Telegram message currently
marked unread in the configured MTI source channel and writes a Markdown
snapshot for human review. The command must not acknowledge messages, send
Telegram output, invoke Codex, or alter the pipeline checkpoint.

## Design

Add `TelegramSource.fetch_unread()` beside the existing checkpoint-oriented
`fetch_after()`. It will connect through the existing configured Telethon
client, enumerate the configured source channel, retain only messages whose
Telegram `unread` flag is true, normalize those messages with the existing
`normalize_message()` function, and return them in ascending message-ID order.
It must retain the existing error boundary and never call a read-acknowledgment
method.

Create `scripts/export_unread_mti.py`. The script loads
`config/mti_digest_rules.toml` using the existing configuration loader,
constructs `TelegramSource`, calls `fetch_unread()`, and writes a Markdown file
specified with `--output`. The document will have a title and generation time,
then one clearly delimited section per message containing the source ID,
timestamp, Telegram link when present, media/reply/forward metadata when
present, and the raw message text. An empty unread set produces a valid
Markdown document stating that no unread messages were found.

## Safety and errors

The export command is read-only with respect to Telegram and the digest state.
It neither imports nor constructs the delivery publisher, Codex runner, state
store, or digest pipeline. Configuration and source errors propagate as a
non-zero script failure with a concise message; the output file is written only
after messages have been fetched successfully.

## Tests

Extend the source tests to prove that unread messages are selected, normalized,
sorted, and not acknowledged. Add focused script tests using an injected source
and clock to verify the populated and empty Markdown documents, plus that a
source failure does not create an output file.

## Scope limits

This feature does not add rule changes, automatic filtering, delivery,
checkpoint updates, or production CLI commands. Once the user runs the export
with their configured Telegram credentials, Codex will read the resulting
Markdown and manually filter it against the requested intelligence criteria.
