# MTI Digest Production Runbook

## Contract

Production is defined by `config/production.toml`. `sudo ./deploy.sh sync`
copies it to `/var/lib/mti-digest/runtime/config/production.toml`, validates it,
compiles the systemd units, verifies them, then activates the runtime. Never edit
`/etc/systemd/system/mti-digest*.{service,timer}`: they are generated artifacts.

The single deployment path owner is `mti_digest.deployment.DeploymentPaths`:

- service account/group: `mti-digest:mti-digest`
- state root and HOME: `/var/lib/mti-digest`
- runtime: `/var/lib/mti-digest/runtime`
- clean Codex home: `/var/lib/mti-digest/codex-runtime`
- environment file: `/etc/mti-digest/mti-digest.env`
- Python and config: `/var/lib/mti-digest/runtime/.venv/bin/python` and
  `/var/lib/mti-digest/runtime/config/production.toml`

The service commits its checkpoint only after Telegram summary and document are
delivered. A crash after delivery may duplicate a report; it must not lose a
message.

## First installation

Run from `/home/user/SNI` as a sudo-capable administrator.

```bash
sudo useradd --system --home-dir /var/lib/mti-digest --create-home --shell /usr/sbin/nologin mti-digest
sudo install -d -o mti-digest -g mti-digest -m 0700 /var/lib/mti-digest /var/lib/mti-digest/work /var/lib/mti-digest/codex-runtime
sudo install -d -o root -g mti-digest -m 0750 /etc/mti-digest
sudo install -o root -g mti-digest -m 0640 /dev/null /etc/mti-digest/mti-digest.env
sudoedit /etc/mti-digest/mti-digest.env
```

The environment file contains the Telegram variables and absolute `MTI_CODEX_BIN`.
It must remain `root:mti-digest`, mode `0640`. Sign in as the service account;
the login must write only to the clean runtime home:

```bash
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime codex login --device-auth
sudo ./deploy.sh init
sudo ./deploy.sh check
```

## Deploy and verify

```bash
sudo ./deploy.sh sync
sudo ./deploy.sh check
sudo systemctl status mti-digest.timer --no-pager
sudo systemctl list-timers mti-digest.timer --all --no-pager
```

For triggered mode, the compiler emits one `OnCalendar` entry for each scheduled
time in the configured timezone, active days, start/end bounds and interval.
For realtime mode it emits separate overnight, start and stop timers. Inspect
the deployed units instead of hand-calculating a calendar:

```bash
sudo systemctl cat mti-digest.service mti-digest.timer
sudo systemd-analyze verify /etc/systemd/system/mti-digest*.service /etc/systemd/system/mti-digest*.timer
```

Run one batch manually only when intended:

```bash
sudo systemctl start mti-digest.service
journalctl -u mti-digest.service --since today
```

## Recovery

If delivery succeeded but checkpoint persistence failed, do not modify state.
Fix the host fault and let the next batch retry; duplicate delivery is expected.
For Codex authentication, repeat the service-account login command above. Do
not reuse `/var/lib/mti-digest/codex` or an administrator's Codex home: it may
contain downloaded plugins and project instructions.
