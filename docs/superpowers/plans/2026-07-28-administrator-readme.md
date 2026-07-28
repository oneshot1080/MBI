# Administrator README Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the repository README a structured, accurate entry point for a new MTI Digest administrator and route detailed work to the authoritative architecture and operations documents.

**Architecture:** Keep one concise README as the orientation layer. It will describe the service model, bounded runtime behaviour, safety invariants, high-level package responsibilities, and a need-to-document navigation table. It will link rather than duplicate implementation details from `docs/architecture/system-overview.md`, operational procedures from `docs/RUNBOOK.md`, and configuration from `config/production.toml`.

**Tech Stack:** Markdown, Git, PowerShell link/content checks.

## Global Constraints

- `README.md` is an orientation document, not a duplicate runbook.
- `config/production.toml` remains the sole production source of truth.
- Realtime wording must state 07:00 backlog batch, 08:00 catch-up then listener start, 08:00–19:00 immediate or micro-batch dispatch, and 19:00 flush/stop.
- Do not place credentials, credential paths, secrets, or destructive recovery commands in README.
- Keep detailed deployment, diagnostics, recovery, rollback and secret management in `docs/RUNBOOK.md`.

---

### Task 1: Replace README with the administrator orientation

**Files:**
- Modify: `README.md`
- Reference: `config/production.toml`
- Reference: `docs/architecture/system-overview.md`
- Reference: `docs/RUNBOOK.md`
- Reference: `docs/CONTRIBUTING.md`

**Interfaces:**
- Consumes: production vocabulary and values: `triggered`, `realtime`, `Asia/Ho_Chi_Minh`, `micro_batch_interval_minutes`, 07:00, 08:00 and 19:00.
- Produces: an administrator-readable README with links to `config/production.toml`, the architecture overview, runbook and contribution guide.

- [ ] **Step 1: Replace the opening summary with purpose and scope**

State that MTI Digest reads one Telegram source read-only, assesses message evidence with Codex under Git-managed rules, and delivers a Telegram summary plus Markdown report. State that the project is MTI-only and config-driven.

- [ ] **Step 2: Add a five-minute operating model**

Use this compact flow, preserving the delivery-before-checkpoint order:

```text
config/production.toml
  -> fetch message IDs after durable checkpoint
  -> Codex extraction and rule-governed synthesis
  -> Telegram summary + Markdown report
  -> commit checkpoint only after both deliveries succeed
```

Explain that a post-delivery checkpoint failure may create a duplicate on retry and that this is preferred to losing a message.

- [ ] **Step 3: Add the runtime mode and schedule section**

Document `triggered` as a compiled systemd timer that processes all messages after the checkpoint and exits. Document realtime with this exact schedule:

| Time (Asia/Ho_Chi_Minh, active days) | Realtime action |
| --- | --- |
| 07:00 | Produce one backlog batch after the durable checkpoint. |
| 08:00 | Catch up 07:00–08:00, then start the realtime listener. |
| 08:00–19:00 | Dispatch immediately or in micro-batches using `micro_batch_interval_minutes`. |
| 19:00 | Flush pending work and stop monitoring. |

State that off-hours messages remain uncheckpointed and are recovered at the next catch-up. Link to `config/production.toml` for the active mode, days, timezone and values.

- [ ] **Step 4: Add the safety guarantees and architecture map**

List three guarantees: Telegram is never marked read; checkpoints advance only after both report outputs are delivered; invalid config or generated units never replace active runtime. Add a concise responsibility table:

| Area | Responsibility |
| --- | --- |
| `config/production.toml` | Mode, schedule, timezone, providers, rules and intervals. |
| `mti_digest/configuration/` | Parse, validate and freeze configuration. |
| `mti_digest/composition/` | Select and wire configured concrete components. |
| `mti_digest/application/` and `mti_digest/domain/` | Provider-independent use cases and business invariants. |
| `mti_digest/adapters/` | Telegram, Codex and filesystem integrations. |
| `mti_digest/runtime/` and `mti_digest/deployment/` | Trigger/realtime execution and generated systemd deployment. |

Link to the architecture overview for dependency rules and extension points.

- [ ] **Step 5: Add administrator navigation and document map**

Add a need-to-document table with exact destinations:

| Need | Open first |
| --- | --- |
| Change rule, provider, mode, schedule or micro-batch interval | `config/production.toml` |
| Deploy, inspect health, rotate credentials, recover or roll back | `docs/RUNBOOK.md` |
| Understand architecture or add an adapter/provider | `docs/architecture/system-overview.md` |
| Change code and run tests | `docs/CONTRIBUTING.md` |

Then add a short document-map section defining README as orientation, architecture as design and extension reference, runbook as production procedure, config as runtime source of truth, and contributing as development practice.

- [ ] **Step 6: Retain and relocate local development instructions**

Keep the existing Python 3.12+/`uv` prerequisites plus `uv sync`, `uv run pytest`, `validate`, and `run --dry-run` commands at the end. Link the production-specific procedure to the runbook.

- [ ] **Step 7: Review the rendered reading order**

Read `README.md` from top to bottom and verify a new administrator learns: purpose, runtime schedule, invariants, architecture map and next document before reaching developer commands.

- [ ] **Step 8: Commit the focused documentation change**

```powershell
git add -- README.md
git commit -m "docs: make README the administrator entry point"
```

### Task 2: Validate documentation accuracy and navigation

**Files:**
- Verify: `README.md`
- Verify: `config/production.toml`
- Verify: `docs/architecture/system-overview.md`
- Verify: `docs/RUNBOOK.md`
- Verify: `docs/CONTRIBUTING.md`

**Interfaces:**
- Consumes: README links and its explicit schedule/configuration claims.
- Produces: evidence that every link resolves and the README agrees with the authoritative documentation.

- [ ] **Step 1: Verify repository-relative Markdown links resolve**

Run this PowerShell check from the repository root:

```powershell
$links = Select-String -Path README.md -Pattern '\]\(([^#)]+)' -AllMatches |
  ForEach-Object { $_.Matches } |
  ForEach-Object { $_.Groups[1].Value } |
  Where-Object { $_ -notmatch '^(https?://|mailto:)' }
$missing = $links | Where-Object { -not (Test-Path -LiteralPath (Join-Path (Get-Location) $_)) }
if ($missing) { $missing; exit 1 }
```

Expected: no output and exit code 0.

- [ ] **Step 2: Verify schedule and configuration terminology**

Run:

```powershell
rg -n 'triggered|realtime|07:00|08:00|19:00|micro_batch_interval_minutes|Asia/Ho_Chi_Minh' README.md config/production.toml docs/architecture/system-overview.md docs/RUNBOOK.md
```

Expected: README includes every required mode/timeline term, and its values agree with the production config and detailed documents.

- [ ] **Step 3: Check Markdown diff quality and isolation**

Run:

```powershell
git diff --check
git diff --name-only HEAD~1..HEAD
```

Expected: no whitespace errors; the focused README commit changes only `README.md`.

- [ ] **Step 4: Record completion in the handoff**

Report that README is now the orientation layer and name the authoritative detail destinations: architecture overview, runbook, production config and contributing guide.
