# MTI Admin UI Design

**Status:** Approved on 2026-09-04

## Purpose

MTI needs a single-operator administration console for the production server
running postmarketOS. The operator uses a Windows workstation. Both devices
are the only nodes on the Tailnet. The console must make production state,
configuration, and allowed operational actions comprehensible without exposing
secrets or source-message content.

The UI is an operational adapter. It does not replace MTI's configuration,
runtime, deployment, or CLI boundaries.

## Deployment Boundary

- Streamlit runs on the postmarketOS server as a dedicated `mti-admin` account.
- It binds to the server's Tailscale address only. It does not listen on
  `0.0.0.0`, sit behind a public reverse proxy, or accept public traffic.
- Tailscale ACLs and the host firewall permit the Windows Tailscale peer only.
- The Tailnet is the authentication boundary; no separate UI login is needed.
- `mti-admin` has no root shell. A dedicated restricted `sudoers` policy allows
  only a fixed MTI privileged-command wrapper with validated arguments.

## Information Architecture

The navigation is a sidebar with three groups.

| Group | Page | Operator purpose |
| --- | --- | --- |
| Monitor | Overview | See the checkpoint, current mode, manifests, deployment plan, and recent operational trail. |
| Monitor | Incidents | Read audit-safe incident details and outbox state without raw source messages. |
| Monitor | Reports and manifests | Browse, render, and download permitted report and manifest artifacts. |
| Control | Config bundle | Inspect, edit, validate, commit, activate, and revert the tracked production TOML bundle. |
| Control | Operations | Run explicitly approved MTI CLI and systemd actions with their impact and prerequisites visible. |
| Control | Maintenance | Run a fixed allowlist of maintenance scripts and view sanitized results. |
| Learn | Docs | Onboard a replacement operator using contextual, versioned explanations linked to authoritative handbook sections. |

The visual language is an operational console rather than a generic analytics
dashboard. The main heading describes the meaningful current state, especially
the committed checkpoint. Evidence is shown before an action. Warnings appear
only when an action has real impact.

## Streamlit Structure

`ui/streamlit_app.py` is the sole entrypoint. It initializes shared session
state and uses `st.navigation` with direct page scripts in `ui/app_pages/`.
Shared UI adapters belong in `ui/_lib/`.

The pages use Streamlit-native controls, Material Symbols icons, sentence
case, forms for multi-field input, bordered containers for distinct operational
groups, and a theme file rather than injected CSS. They remain usable on narrow
screens by avoiding fixed multi-column control layouts.

Long-running work reserves its output container before execution and displays
a spinner. Expensive read models use bounded TTL caches. Stateful selections
have stable widget keys.

## Read Models And Safe Rendering

The console reuses existing MTI boundaries:

- `load_production_config()` provides typed configuration and validation.
- `SystemdCompiler` provides deployment-plan preview.
- `mti_digest.cli.main()` is called with injected streams for CLI operations.
- Incident audit readers and state browsers supply audit-safe views.
- Existing maintenance scripts are called through a fixed command registry.

The UI removes sensitive fields before they reach a Streamlit element. It never
prints token values, API hashes, session contents, source-channel identifiers,
destination-chat identifiers, raw message text, or environment-file contents.
It may show only whether required variables are set or missing.

## Configuration Editing

The Config bundle page manages only the TOML members declared by the active
`production.toml` entrypoint. It cannot edit arbitrary server paths.

Saving a change follows this transaction:

1. Read the tracked file from the production checkout.
2. Edit one declared bundle member and show a secret-safe unified diff.
3. Parse TOML and run typed production-config validation using the same loader
   as MTI.
4. Create a timestamped backup within the approved checkout backup area.
5. Require an explicit confirmation before changing the checkout.
6. Write atomically and create a Git commit containing machine-readable audit
   trailers for the UI action, bundle hash, and selected activation mode.
7. Record the sanitized outcome in the operator audit log.
8. Either leave the commit for the next triggered batch or run immediate
   activation, as chosen by the operator.

The immediate path runs the existing approved deployment process through the
restricted privileged wrapper. The scheduled path changes only the tracked
checkout and is loaded by the next triggered service invocation. Reverting a
configuration change creates an explicit `git revert` commit; it never silently
overwrites a file or resets history.

## Operations

Read-only actions can run without a destructive confirmation. All other
actions show their equivalent command, prerequisites, side effects, and an
explicit confirmation control.

| Category | Examples | Guard |
| --- | --- | --- |
| Read-only | status, validate, incident status/show/explain, deployment preview | Safe output rendering and bounded inputs. |
| External delivery | delivery probe | Visible command and explicit operator action. |
| Batch execution | dry-run, real run | Dry-run defaults on. A real run requires acknowledgement of delivery and checkpoint movement. |
| State mutation | bootstrap, rebase, migrate-state, config activation, rollback | Two-step confirmation, exact argument validation, audit record, and restricted privileged wrapper where needed. |
| Realtime | start/stop only when configured | Disabled unless `service.mode = "realtime"`; controlled as a systemd operation rather than a browser-bound process. |
| Maintenance | approved analysis/export/readiness/quality commands | Fixed registry only; no user-supplied executable or shell text. |

No page executes arbitrary shell input. The UI shows the exact approved command
for transparency, but command construction is argument-based, not shell-based.

## Documentation Experience

The Docs page is a curated operator-onboarding layer above the versioned
handbook. It does not duplicate the handbook as an independent mutable source
of truth.

Each UI field and action has a stable documentation identifier that resolves
to:

- a concise Vietnamese explanation;
- valid values or expected state;
- operational impact and prerequisites;
- the relevant committed Markdown path and heading; and
- links to related manifest, configuration, or incident views where helpful.

The Docs page supports searching tracked documentation. Contextual help from
other pages opens the exact explanation. Documentation always comes from the
same production checkout as the active UI so a new operator reads instructions
that match the deployed system.

## Failures And Audit

Errors are shown with the safe CLI error category, exit code, a concise next
step, and a link to the matching runbook section. Raw tracebacks and unsafe
process output are not rendered to the browser.

Every configuration save, activation request, privileged operation, and
rollback records its timestamp, action, selected arguments after redaction,
config hash, Git commit when applicable, exit result, and sanitized output.
The audit log is append-only from the UI's perspective.

## Validation Strategy

- Plain pytest covers config-member selection, TOML validation, redaction,
  documentation mapping and search, command allowlists, audit-event shape, and
  rollback preparation.
- Streamlit `AppTest` covers entrypoint/page loading, navigation, field-level
  docs links, edit confirmation, activation choice, and destructive-operation
  guards.
- Integration tests use a temporary Git checkout and a fake privileged runner.
  They do not use Telegram, systemd, production files, or production secrets.
- The development quality gate includes `ui` in Ruff and mypy coverage, then
  runs the complete test suite.

## Acceptance Criteria

1. The server UI accepts only the approved Tailscale peer and no public bind.
2. Every production TOML bundle member is inspectable and directly editable
   through the validated Git-backed save flow.
3. The operator can choose scheduled or immediate activation after a save.
4. All exposed commands and scripts are allowlisted, confirmed according to
   impact, audited, and secret-safe.
5. Incident, report, and manifest views do not display raw source messages or
   secret material.
6. A new operator can use Docs to understand every displayed parameter and
   reach the authoritative runbook section.
7. Full lint, formatting, typing, unit, Streamlit, and isolated integration
   checks pass.
