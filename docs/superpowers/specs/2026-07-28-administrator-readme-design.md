# Administrator README design

## Purpose

Make `README.md` the structured entry point for a newly assigned MTI Digest
administrator. Within five minutes, the reader must understand what the
service does, when it runs, the safety guarantees it preserves, where its
high-level components live, and which detailed document to open next.

The README is not a replacement for implementation or operations references.
It orients the reader and links them to the authoritative detail.

## Audience and success criteria

The primary reader is an administrator who has not previously seen the
repository. They should be able to answer all of the following without reading
source code:

1. What input is consumed, what processing happens, and what outputs are sent.
2. Which configuration file controls production behaviour and when a change
   becomes effective.
3. How `triggered` and `realtime` execution differ, including the realtime
   timeline.
4. Which operational guarantees must not be bypassed.
5. Where to find deployment, recovery, architecture, configuration and
   contribution detail.

## README structure

`README.md` will contain these sections, in this order:

1. **Purpose and scope** — MTI-only service, Telegram input, Codex assessment,
   Telegram summary and Markdown report output.
2. **Five-minute operating model** — a compact flow from
   `config/production.toml` through message retrieval, analysis, delivery and
   checkpoint commit.
3. **Runtime schedule** — the distinction between `triggered` and `realtime`;
   realtime explicitly documents the 07:00 backlog batch, 08:00 catch-up and
   listener start, 08:00–19:00 immediate or configured micro-batching, and
   19:00 flush/stop.
4. **Non-negotiable safety guarantees** — read-only Telegram source,
   checkpoint only after both outputs are delivered, and fail-closed config and
   deployment validation.
5. **Architecture and ownership map** — config, configuration, composition,
   application/domain, adapters, runtime and deployment, described at the
   responsibility level rather than by implementation detail.
6. **Administrator navigation table** — a need-to-document mapping for
   configuration changes, deployment, health checks, recovery, architecture and
   extension work.
7. **Document map** — explicit roles for README, system overview, runbook,
   configuration and contribution guide.
8. **Local development** — existing requirements and safe validation commands.

## Document ownership

| Document or file | Owns |
| --- | --- |
| `README.md` | Orientation, high-level model, schedule, safety guarantees and navigation. |
| `docs/architecture/system-overview.md` | Config-based architecture, SOLID boundaries, dependency rules and extension points. |
| `docs/RUNBOOK.md` | Bootstrap, production deployment, diagnostics, recovery, rollback and secrets. |
| `config/production.toml` | The sole production source of truth for mode, schedule, timezone, providers, rules and intervals. |
| `docs/CONTRIBUTING.md` | Development and verification conventions. |

README must link to these sources instead of duplicating long commands,
credential instructions or recovery procedures. It must not contain secrets,
credential paths or destructive recovery commands.

## Verification

After the README update:

1. Check every Markdown link resolves to a tracked target.
2. Compare the documented schedule and configuration terminology with
   `config/production.toml`, the architecture overview and the runbook.
3. Review the README top-to-bottom as a new administrator: it must establish
   the system purpose, runtime model, safety boundaries and next-document
   choices without requiring source-code reading.
4. Run `git diff --check` to reject formatting errors.
