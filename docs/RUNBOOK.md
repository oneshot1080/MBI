# MTI Digest Operations Runbook

## Operating model

`config/production.toml` is the sole production entrypoint. It selects mode,
active days, timezone, provider keys, rule bundle, schedule and interval; a
Git change becomes active only with the next deployment or batch.

In `triggered` mode a compiled systemd timer runs one digest. In `realtime`
mode, 07:00 reports checkpoint backlog, 08:00 performs a second catch-up then
opens the listener, 08:00–19:00 uses immediate or micro-batch dispatch, and
19:00 flushes before stopping. Off-hours messages are recovered from the
durable checkpoint at the next catch-up.

The service commits the checkpoint only after sending both the Telegram
summary and Markdown document. Therefore delivery can be duplicated after a
crash or uncertain state commit; that is safer than silently losing messages.

For each Codex stage the runner creates a service-owned `0700` execution
directory under the report state. It writes only normalized input, a secret-free
rules projection, fixed prompt, and a copied output schema there, then starts
Codex with that directory as its working directory. No repository path,
Telegram credential, destination, or pipeline state is passed to Codex.

The service does not execute the Git checkout. During deployment, `deploy.sh`
copies only the package, rules, and dependency metadata into
`/var/lib/mti-digest/runtime`, creates its virtual environment there, and the
unit makes `/home/user/SNI` inaccessible. Codex therefore cannot read the
checkout; its working directory remains the per-stage private directory.

`deploy.sh sync` stages and validates the replacement runtime while the active
runtime remains untouched. It then compiles units and runs `systemd-analyze
verify` before stopping scheduling. Any staging failure leaves deployed runtime
and units running.

## Local verification evidence (2026-07-20)

The following checks were run from this repository checkout on Windows with
Python 3.12.12. They verify repository behaviour only; they do **not** claim
that Telegram, Codex authentication, systemd, or a production host were
validated from this machine.

```text
uv run pytest -q                         # 126 passed, 1 skipped
uv run pytest tests/test_acceptance.py -v # 6 passed
uv run python -m mti_digest --help       # validate, bootstrap, run, status
legacy_terms=('gr''oq' 'cere''bras' 'SNI''Processor' 'MTI''Processor' 'listen''ner' 'Restart=''always')
legacy_pattern="$(IFS='|'; printf '%s' "${legacy_terms[*]}")"
git grep -n -E "$legacy_pattern" -- ':!docs/superpowers/specs/2026-07-20-mti-digest-design.md' ':!docs/superpowers/plans/2026-07-20-mti-digest.md'
                                         # no matches (exit 1 is expected)
```

The assembled pattern is equivalent to the legacy-term check used for the
handoff. Its pieces are intentional: a literal copy of a forbidden term in
this runbook would make the repository scan match the runbook itself.

Run the production commands below only on the target Linux host after its
Telegram session and the `mti-digest` service account's Codex device login are
available. Record that host's resolved Codex path/version and
`systemd-analyze calendar` output with the deployment change; do not infer
them from this local check.

## One-time production setup

Run all deployment commands from `/home/user/SNI` on the production host.
`deploy.sh` must be run with `sudo` from that exact directory.

1. Create the dedicated service account and its private directories. Create
   `/etc/mti-digest/mti-digest.env` with `MTI_API_ID`, `MTI_API_HASH`,
   `MTI_SOURCE_SESSION`, `MTI_SOURCE_CHANNEL`, `MTI_BOT_TOKEN`,
   `MTI_DESTINATION_CHAT`, and an absolute `MTI_CODEX_BIN`. Do not put
   credentials in the repository.
   The deploy script requires the file to be owned by `root:mti-digest` and
   mode `0640` (not `0600`): the service account needs read access while no
   other users do.

   ```bash
   sudo useradd --system --home-dir /var/lib/mti-digest --create-home --shell /usr/sbin/nologin mti-digest
   sudo install -d -o mti-digest -g mti-digest -m 0700 /var/lib/mti-digest /var/lib/mti-digest/codex
   sudo install -d -o root -g mti-digest -m 0750 /etc/mti-digest
   sudo install -o root -g mti-digest -m 0640 /dev/null /etc/mti-digest/mti-digest.env
   sudoedit /etc/mti-digest/mti-digest.env
   uv sync --frozen
   ```

2. Sign the service account into the ChatGPT-backed Codex CLI. Complete the
   device-auth flow in the browser when prompted. The login belongs under the
   service account's state directory, not an administrator's home directory.

   ```bash
   sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex codex login --device-auth
   ```

3. Authenticate the Telegram source account and verify access to the configured
   source channel. This interactive command creates the service-owned session.

   ```bash
   sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex MTI_API_ID="$MTI_API_ID" MTI_API_HASH="$MTI_API_HASH" MTI_SOURCE_SESSION="$MTI_SOURCE_SESSION" /home/user/SNI/.venv/bin/python scripts/setup_telegram_session.py --config /home/user/SNI/config/production.toml
   ```

   The required command form is:

   ```bash
   sudo -u mti-digest /home/user/SNI/.venv/bin/python scripts/setup_telegram_session.py --config /home/user/SNI/config/production.toml
   ```

   It must be run with `MTI_API_ID`, `MTI_API_HASH`, and
   `MTI_SOURCE_SESSION` available to that account. Do not copy their values
   into shell history; use a root-managed wrapper or a temporary protected
   environment when running it.

4. Initialise the service and timer. At first installation it bootstraps to the
   newest source message, deliberately discarding the existing backlog and
   producing no report.

   ```bash
   sudo ./deploy.sh init
   ```

5. Revalidate and inspect it.

   ```bash
   sudo ./deploy.sh sync
   sudo ./deploy.sh check
   ```

## Normal deployment

After `git push production master` updates `/home/user/SNI`, run:

```bash
sudo ./deploy.sh sync
sudo ./deploy.sh check
```

`sync` installs dependencies, validates Codex and the Telegram session, reloads
the unit files, and restarts only the timer. It does not bootstrap again and
does not fetch or report messages. A rule-only change is made in
`config/production.toml` and its included rule bundle follows the same flow.

### Push-triggered deployment

If the bare production repository is `/home/user/repo/SNI.git`, install this
hook as `/home/user/repo/SNI.git/hooks/post-receive`. It deploys only pushes to
`master`; pushes to other branches do not change the running service.

```sh
#!/bin/sh
set -eu

TARGET=/home/user/SNI
GIT_DIR=/home/user/repo/SNI.git
DEPLOY="$TARGET/deploy.sh"

export PATH=/home/user/.local/bin:/usr/local/bin:/usr/bin:/bin

deploy_master=0
while read -r oldrev newrev refname; do
    if [ "$refname" = refs/heads/master ] && \
       [ "$newrev" != 0000000000000000000000000000000000000000 ]; then
        deploy_master=1
    fi
done

if [ "$deploy_master" -ne 1 ]; then
    echo "[CI/CD] No master update; deployment skipped."
    exit 0
fi

echo "[CI/CD] Checking out master into $TARGET..."
git --work-tree="$TARGET" --git-dir="$GIT_DIR" checkout -f master

cd "$TARGET"
echo "[CI/CD] Syncing MTI runtime..."
sudo -n "$DEPLOY" sync
echo "[CI/CD] Checking MTI runtime..."
sudo -n "$DEPLOY" check
echo "[CI/CD] MTI deployment complete."
```

On the production host, make the hook executable and allow only the two
required deployment commands without a password. Replace `user` with the Unix
account that receives the Git push.

```bash
chmod 0700 /home/user/repo/SNI.git/hooks/post-receive
sudo visudo -f /etc/sudoers.d/mti-digest-deploy
```

The sudoers file contains exactly:

```text
user ALL=(root) NOPASSWD: /home/user/SNI/deploy.sh sync, /home/user/SNI/deploy.sh check
```

Verify it before the first push:

```bash
sudo visudo -cf /etc/sudoers.d/mti-digest-deploy
sudo -n /home/user/SNI/deploy.sh check
```

To run the next batch immediately, without waiting for the timer:

```bash
sudo systemctl start mti-digest.service
journalctl -u mti-digest.service --since today
```

Check the schedule, state, latest manifest, and service logs:

```bash
sudo ./deploy.sh check
sudo -u mti-digest env MTI_STATE_DIR=/var/lib/mti-digest /home/user/SNI/.venv/bin/python -m mti_digest status --config /home/user/SNI/config/production.toml
journalctl -u mti-digest.service --since today
```

## Safe diagnostics

Use a dry run to fetch and analyze current new messages while retaining the
checkpoint and avoiding Telegram delivery:

```bash
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex MTI_STATE_DIR=/var/lib/mti-digest MTI_REPORT_DIR=/var/lib/mti-digest/reports /home/user/SNI/.venv/bin/python -m mti_digest run --dry-run --config /home/user/SNI/config/production.toml
```

Reports are retained under `/var/lib/mti-digest/reports` for the configured
`report.retention_days`; successful normal runs remove expired report files and
temporary run artefacts. Copy any report needed for longer retention before it
expires.

### Delivery probe

After changing Telegram delivery code, keep the timer stopped and send one
manual transport probe. It delivers a clearly labelled summary and
`mti-delivery-probe.md` attachment, but never reads source messages or changes
the checkpoint:

```bash
sudo sh -c 'set -a; . /etc/mti-digest/mti-digest.env; set +a; exec runuser -u mti-digest -- env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex MTI_STATE_DIR=/var/lib/mti-digest MTI_REPORT_DIR=/var/lib/mti-digest/reports /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest probe-delivery --config /var/lib/mti-digest/runtime/config/production.toml'
```

Confirm that both probe messages arrive, then re-enable normal scheduling:

```bash
sudo systemctl enable --now mti-digest.timer
sudo systemctl reset-failed mti-digest.service
```

### Production readiness checker

Run the standalone readiness checker before a deployment or while diagnosing a
host. It prints one `PASS`, `FAIL`, or `SKIP` line per check and exits non-zero
when a required check fails. It never prints credential values.

From a clean local checkout, run static checks only:

```bash
uv run python scripts/check_production_readiness.py local --config config/production.toml
```

On the production host, run runtime checks as the service account. This checks
the service-owned session and Codex executable, then performs the existing
Codex validation probe; it does not read Telegram or deliver a report.

```bash
sudo sh -c 'set -a; . /etc/mti-digest/mti-digest.env; set +a; exec runuser -u mti-digest -- env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex MTI_STATE_DIR=/var/lib/mti-digest MTI_REPORT_DIR=/var/lib/mti-digest/reports /home/user/SNI/.venv/bin/python /home/user/SNI/scripts/check_production_readiness.py runtime --config /home/user/SNI/config/production.toml'
```

Use `full` only when a non-delivering Telegram and Codex dry run is wanted. It
may read source messages and create a Markdown report, but it does not send a
Telegram message or advance the checkpoint.

```bash
sudo sh -c 'set -a; . /etc/mti-digest/mti-digest.env; set +a; exec runuser -u mti-digest -- env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex MTI_STATE_DIR=/var/lib/mti-digest MTI_REPORT_DIR=/var/lib/mti-digest/reports /home/user/SNI/.venv/bin/python /home/user/SNI/scripts/check_production_readiness.py full --config /home/user/SNI/config/production.toml'
```

## Recovery and failures

### `delivered_uncommitted` manifest

This status means both Telegram messages were delivered but the state checkpoint
was not confirmed. Do **not** manually advance `state.json`. The next scheduled
run will retry the same messages and may send a duplicate. Compare the report's
run ID and source message IDs before acting on it. Investigate filesystem space,
permissions, and journal errors; then let a successful run commit naturally.

### Telegram flood waits or source failures

Telethon can report a flood wait. Do not restart the service repeatedly. Read
the requested delay and wait for it to elapse; the checkpoint remains unchanged
and the next run retries safely. Check source-channel access and the
service-owned session with `sudo ./deploy.sh check` before re-authenticating.

### Codex authentication, quota, or expiry

`deploy.sh check` runs a constrained Codex readiness probe. If it fails after a
session expiry, sign in again as `mti-digest` using the device-auth command
above. If it reports a quota or service error, wait for account capacity or
service recovery; do not add provider keys or bypass the constrained execution
flags. The next run will retain the same checkpoint.

### Token rotation

Rotate Telegram API credentials, bot token, or destination chat credentials in
the relevant external service first. Update only
`/etc/mti-digest/mti-digest.env` through `sudoedit`, preserve `root:mti-digest`
ownership and `0640`, then run `sudo ./deploy.sh check`. Never commit a
credential, session file, report, or service state to Git. Previously exposed
legacy secrets must be revoked rather than copied into this system.

### Forced bootstrap (last resort)

Bootstrap records the latest source message ID and intentionally discards every
pending message before it. It is never part of normal deployment or recovery.
Use it only when an authorised decision is to abandon the pending queue. Stop
the timer, preserve state and manifests for audit, remove the state only after
approval, run `bootstrap` once as `mti-digest`, then restore the timer. This
operation cannot recover discarded messages.

## Rollback

Rollback code with Git, run `sudo ./deploy.sh sync`, and keep the existing
state directory. Never roll back by restoring an old checkpoint: that can cause
large duplicate batches. The legacy `sni.service` is deliberately removed by
`deploy.sh init`; it is not a rollback target for this MTI-only application.
