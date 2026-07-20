# MTI Security Digest

MTI Security Digest reads new messages from one Telegram source channel on a
weekday schedule, asks Codex to assess them against centrally managed rules,
and sends a short Telegram summary plus a Markdown report.

This is an MTI-only batch system. It has no realtime listener, no legacy SNI
module, and no alternative LLM provider. The operational contract is:

1. The systemd timer invokes one `python -m mti_digest run` each weekday hour
   from 07:00 through 18:00 in `Asia/Ho_Chi_Minh`.
2. The source fetches every message with an ID after the committed checkpoint;
   Telegram's unread flag is never changed.
3. Codex treats Telegram content as untrusted data, extracts evidence in
   batches, then synthesizes findings under `config/mti_digest_rules.toml`.
4. A report is delivered before the checkpoint advances. If delivery succeeds
   but checkpoint persistence fails, the next run can send a duplicate rather
   than lose messages.

The only business policy is in
[`config/mti_digest_rules.toml`](config/mti_digest_rules.toml). Change rules,
catalogs, severity thresholds, priorities, and report retention there, review
the change, then deploy it with `sudo ./deploy.sh sync`.

## Local development

Python 3.12+ and `uv` are required.

```bash
uv sync
uv run pytest
uv run python -m mti_digest validate --config config/mti_digest_rules.toml
```

`validate` also checks that the configured Codex executable and authenticated
service account can complete a harmless structured-output probe. It does not
read Telegram messages.

For a non-delivering test after bootstrap, use:

```bash
uv run python -m mti_digest run --dry-run --config config/mti_digest_rules.toml
```

The dry run can still contact Telegram and Codex; it renders a report but does
not send it or advance the checkpoint. See [the runbook](docs/RUNBOOK.md) for
the production bootstrap, credentials, recovery, and deployment procedure.
