# MTI Security Digest

MTI Security Digest reads new messages from one Telegram source channel on a
weekday schedule, asks Codex to assess them against centrally managed rules,
and sends a short Telegram summary plus a Markdown report.

This is an MTI-only, config-driven system. The operational contract is:

1. [`config/production.toml`](config/production.toml) selects `triggered` or
   `realtime` mode, providers, active days, timezone, schedule and interval.
2. The source fetches every message with an ID after the committed checkpoint;
   Telegram's unread flag is never changed.
3. Codex treats Telegram content as untrusted data, extracts evidence in
   batches, then synthesizes findings under the included rule bundle.
4. A report is delivered before the checkpoint advances. If delivery succeeds
   but checkpoint persistence fails, the next run can send a duplicate rather
   than lose messages.

Configuration and rules are Git-managed. Change a setting, review it, then
deploy with `sudo ./deploy.sh sync`; it takes effect only on the next batch or
service restart. See [the architecture overview](docs/architecture/system-overview.md).

## Local development

Python 3.12+ and `uv` are required.

```bash
uv sync
uv run pytest
uv run python -m mti_digest validate --config config/production.toml
```

`validate` also checks that the configured Codex executable and authenticated
service account can complete a harmless structured-output probe. It does not
read Telegram messages.

For a non-delivering test after bootstrap, use:

```bash
uv run python -m mti_digest run --dry-run --config config/production.toml
```

The dry run can still contact Telegram and Codex; it renders a report but does
not send it or advance the checkpoint. See [the runbook](docs/RUNBOOK.md) for
the production bootstrap, credentials, recovery, and deployment procedure.
