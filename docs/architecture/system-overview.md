# System overview

Read this page first when taking ownership of MTI Digest. It explains the system
at its highest abstraction level; implementation packages follow the same names.

## One-page model

```
config/production.toml
        │ validates, hashes, selects components and runtime mode
        ▼
configuration/ ──► composition/ ──► application/ ──► domain/
                         │                 ▲
                         ▼                 │ ports only
                    adapters/ ─────────────┘
                         │
                         ▼
                runtime/ + deployment/
```

`config/production.toml` is the sole production entry point. It references the
legacy rule bundle during migration and declares provider selections, schedule,
timezone and mode. A configuration is immutable after process startup: a Git
change becomes active only with the next deployment/batch.

## What must never change

1. Telegram is read-only; a message is identified by its monotonic ID.
2. A checkpoint advances only after both report outputs are delivered.
3. Checkpoint writes are atomic and never move backward.
4. Invalid config or invalid generated systemd units never replace the active
   runtime.

## Runtime modes

`triggered` uses a compiled systemd timer. It fetches all IDs after the durable
checkpoint and exits after a successful processing run.

`realtime` is deliberately bounded. On configured active days, the 07:00 unit
reports all backlog after the checkpoint (including a weekend when Monday).
At 08:00, the listener starts only after a second catch-up for 07:00–08:00.
Between 08:00 and 19:00 it dispatches immediately or in micro-batches using
`micro_batch_interval_minutes`. At 19:00 it flushes and stops. Messages during
off-hours remain recoverable because they were not checkpointed.

## Where to make a change

| Need | Change first |
| --- | --- |
| Rule, provider key, mode, interval, schedule | `config/production.toml` |
| Configuration validation | `mti_digest/configuration/` |
| Business flow/invariant | `mti_digest/application/` or `mti_digest/domain/` |
| Telegram, Codex, persistence integration | `mti_digest/adapters/` |
| Triggered/realtime behaviour | `mti_digest/runtime/` |
| Generated systemd units | `mti_digest/deployment/` |
| Wiring concrete components | `mti_digest/composition/` |

No package under `domain/` or `application/` may import an adapter or deployment
module. New infrastructure is introduced by adding a port implementation and
registering it in composition; existing high-level use cases do not change.
