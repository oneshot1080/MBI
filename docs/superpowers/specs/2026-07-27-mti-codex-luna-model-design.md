# MTI fixed Codex Luna model

## Goal

Run every MTI extraction and synthesis invocation with the fixed Codex model
`gpt-5.6-luna`, so the scheduled digest has a predictable cost and model
choice.

## Configuration

Add `model = "gpt-5.6-luna"` to the existing `[codex]` section of
`config/mti_digest_rules.toml`.  The configuration parser exposes that value
through `CodexConfig`; no model name is hard-coded in the invocation code.

## Runtime behavior

`CodexRunner._invoke()` adds `--model <configured model>` to the `codex exec`
argument list before both extraction and synthesis calls.  All current safety
controls remain unchanged: the ephemeral session, read-only sandbox, output
schema, result-file validation, timeout, and retry count.

The `validate` readiness probe uses the same configured model.  A deployment
therefore fails during validation if the service account cannot access Luna,
rather than failing at the next scheduled report.

## Tests and acceptance criteria

Tests will first assert that configuration requires and retains the model
value, and that both the production invocation and readiness probe pass it to
the Codex CLI.  Existing configuration and Codex tests must remain green.

Acceptance is met when `mti-digest validate` succeeds on production and the
next successful manifest/report is produced with the configured model.
