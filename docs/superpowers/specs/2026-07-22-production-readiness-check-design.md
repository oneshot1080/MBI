# Production Readiness Check Design

## Goal

Provide one non-destructive command that checks whether the MTI digest
repository and a production host meet the operational prerequisites for a safe
deployment.

## Command

Add `scripts/check_production_readiness.py` with a required mode:

```text
local | runtime | full
```

The command accepts `--config`, defaulting to
`config/mti_digest_rules.toml`. It prints one line per check with a stable
`PASS`, `FAIL`, or `SKIP` status and returns zero only when all required checks
pass. It never prints the values of environment variables.

## Modes

### `local`

Runs without credentials or network access. It verifies the configuration file
can be parsed using placeholder values for every referenced environment
variable, checks that the service and timer unit files contain the expected
MTI paths and schedule, checks the deployment script and runbook exist, and
reports the current Git worktree status. A dirty worktree is a failure.

### `runtime`

Includes every `local` check. It then loads the real process environment,
validates the application configuration, verifies that `MTI_SOURCE_SESSION`
is an absolute path below `/var/lib/mti-digest`, checks that the session is
readable, verifies `MTI_CODEX_BIN` is absolute and executable, and runs the
existing `mti_digest validate` probe. It does not contact Telegram or deliver
a report.

### `full`

Includes every `runtime` check. It runs `mti_digest run --dry-run` with the
configured state and report directories. The dry run may read Telegram and use
Codex, but must not send Telegram output or advance the checkpoint. Its report
path and run status are displayed without exposing secrets.

## Integration

`deploy.sh check` remains the authoritative production operator command. A
follow-up change may invoke `check_production_readiness.py runtime` from it
only after the standalone script and tests are verified. The script is also
documented in `docs/RUNBOOK.md` as the recommended pre-deployment and
post-deployment check.

## Error handling

Each check converts expected configuration, subprocess, filesystem, and Git
errors into a `FAIL` record and continues with independent checks. A missing
prerequisite causes dependent checks to be `SKIP`, rather than an unhandled
exception. Unexpected exceptions return a non-zero process status with an
error message that contains no environment values.

## Tests

Tests use temporary directories and dependency injection for command execution
and Git status. They cover a clean local check, a dirty worktree failure,
missing runtime prerequisites, a successful mocked validation, and dry-run
failure propagation. No test reads real credentials, reaches Telegram, invokes
Codex, or changes a checkpoint.

## Non-goals

The script does not create users, environment files, Telegram sessions,
systemd units, or sudo rules. Those remain explicit production operator
actions in the runbook. It does not replace `deploy.sh init`, `sync`, or
`check`.
