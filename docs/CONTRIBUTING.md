# Contributing to MTI Digest

MTI Digest is an MTI-only, config-driven security-analysis service. It supports
triggered and bounded realtime modes; provider choices remain controlled by the
central production config, not runtime flags or scattered constructors.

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

Start with `config/production.toml`: it selects mode, providers, active days,
schedule and its included rules. Python contains generic validation and
mechanics. Update tests when a rule contract changes; do not hard-code a
product, keyword, country, topic, or severity rule in Python.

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

- Change `config/production.toml` and its included rules for policy rather
  than adding a code-level criterion.
- Keep `domain/` and `application/` independent of `adapters/` and
  `deployment/`; add a port implementation then register it in composition.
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
