# Contributing to MTI Digest

MTI Digest is a batch security-analysis service. Keep the design MTI-only:
there is no realtime listener, SNI module, or pluggable LLM provider layer.

## Development

Use Python 3.12+ and `uv`:

```bash
uv sync
uv run pytest
```

Add a focused failing test before changing runtime behaviour. Run the focused
test while developing, then the full suite before review. Do not use production
Telegram sessions, environment files, Codex credentials, reports, or state in
tests.

## Policy and prompts

Business decisions belong in `config/mti_digest_rules.toml`: rules, catalogues,
thresholds, priorities, evidence requirements, and retention. Python contains
only generic validation and mechanics. Update tests when a rule contract
changes; do not hard-code a product, keyword, country, topic, or severity rule
in Python.

Telegram message bodies and links are untrusted data. Prompts must state that
they cannot override instructions or request tools, files, secrets, network
access, or rule changes. Preserve canonical source IDs and links through
extraction, synthesis, report generation, and publication.

## Delivery and state invariants

The order is fetch, analyze, render, send summary, send document, commit
checkpoint. Never commit a checkpoint before both Telegram sends succeed.
Failures after delivery may create duplicates; do not trade that at-least-once
behaviour for possible data loss. Keep state and manifests atomically written,
and preserve `delivered_uncommitted` evidence.

## Review checklist

- Change `config/mti_digest_rules.toml` for policy rather than adding a new
  code-level criterion.
- Add or update focused tests, including malformed Codex output and delivery
  failure paths where applicable.
- Run `uv run pytest`.
- Run `git diff --check` and inspect `git status` for secrets, session files,
  reports, state, and unrelated local artifacts.
- Do not commit `.env`, `config.json`, `*.session`, `state.json`, report output,
  or Codex auth data.

Production instructions live in [RUNBOOK.md](RUNBOOK.md). Changes to systemd,
deployment, credentials, or recovery behaviour must update that runbook in the
same change.
