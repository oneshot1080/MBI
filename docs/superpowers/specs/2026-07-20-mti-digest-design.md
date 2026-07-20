# MTI Scheduled Codex Digest — Design Specification

**Date:** 2026-07-20
**Status:** Approved in conversation; awaiting review of this written specification
**Scope:** Replace the existing application with a new MTI-only scheduled batch pipeline

## 1. Objective

Rebuild the current repository as an MTI-only application that periodically reads every Telegram message newer than its own checkpoint, asks Codex to evaluate the complete batch against centrally managed security rules, and sends a short Telegram summary with a Markdown report.

The system prioritizes complete coverage, traceability, and loss avoidance over real-time delivery. It runs unattended on the production server without interactive Codex approval.

## 2. Scope and non-goals

### In scope

- A clean implementation in the existing Git repository and production directory.
- A new `mti_digest` Python package with one command-line entry point.
- Telegram batch ingestion from the MTI channel.
- Codex CLI analysis using the operator's existing ChatGPT account.
- Centralized business rules in `config/mti_digest_rules.toml`.
- A short Telegram notification and attached Markdown report.
- A new systemd oneshot service and timer.
- Atomic checkpointing, run manifests, validation, tests, and an operations runbook.
- Removal of the old runtime, old application code, and `sni.service` during migration.

### Out of scope

- SNI processing of any kind.
- A shared MTI/SNI framework or multi-profile provider abstraction.
- Real-time listeners, long-running workers, internal schedulers, or retry loops.
- Groq, Cerebras, or other LLM providers.
- Web research during automated analysis.
- Catch-up execution for missed systemd schedules.
- A dashboard, search UI, or historical analytics platform.

SNI requires low-latency processing and will be designed as a separate system later.

## 3. Architecture

The production path is:

```text
mti-digest.timer
    -> mti-digest.service (Type=oneshot)
    -> configuration validation and exclusive lock
    -> Telegram fetch after checkpoint
    -> normalization and chunking
    -> Codex extraction for each chunk
    -> Codex batch synthesis
    -> deterministic validation and Markdown rendering
    -> Telegram summary and document delivery
    -> atomic checkpoint commit
```

The application contains these bounded components:

- `mti_digest/config.py`: load, normalize, and validate TOML configuration.
- `mti_digest/source.py`: connect to Telegram and fetch all messages after a checkpoint.
- `mti_digest/state.py`: bootstrap, load, and atomically commit pipeline state and manifests.
- `mti_digest/codex.py`: construct isolated Codex invocations and parse structured output.
- `mti_digest/pipeline.py`: coordinate chunks, coverage validation, synthesis, and delivery.
- `mti_digest/report.py`: deterministically render Markdown and the short notification.
- `mti_digest/publisher.py`: deliver the summary and Markdown file to Telegram.
- `mti_digest/cli.py`: expose `validate`, `bootstrap`, `run`, `status`, and dry-run behavior.

The normal invocation is:

```bash
/home/user/SNI/.venv/bin/python -m mti_digest run \
  --config /home/user/SNI/config/mti_digest_rules.toml
```

Python owns execution, validation, security boundaries, state, and presentation. Codex owns semantic evaluation only.

## 4. Central rules configuration

`config/mti_digest_rules.toml` is the only source of MTI business policy. It contains:

- Stable profile metadata and report language.
- Non-secret Telegram source and destination identifiers.
- Names of environment variables that contain secrets and session paths.
- Batch size and character limits.
- Analysis thresholds and evidence requirements.
- Enabled rule definitions and their stable IDs.
- Priority mapping.
- Product lists, regions, platforms, target types, topics, keywords, and signals.
- Report retention and presentation options.

Illustrative structure:

```toml
[profile]
id = "mti"
timezone = "Asia/Ho_Chi_Minh"
language = "vi"

[telegram]
source_channel = "MTI"
destination_chat_env = "MTI_DESTINATION_CHAT"
session_env = "MTI_TELEGRAM_SESSION"
bot_token_env = "MTI_BOT_TOKEN"

[batch]
max_messages = 30
max_characters = 100000

[evaluation]
minimum_confidence = 0.60
deduplicate = true

[[rules]]
id = "vulnerability-high"
enabled = true
priority = "high"
description = "Lỗ hổng có CVSS từ 7.0 trở lên"
cvss_min = 7.0
```

The complete initial policy covers at least:

- Vulnerabilities with CVSS 7.0 or higher.
- Critical vulnerabilities, including zero-days, CVSS 9.0 or higher, active exploitation, or public exploits.
- Vulnerabilities in popular products configured in the TOML catalog.
- New malware or malware families targeting Asia or Southeast Asia.
- Banking malware.
- Android malware targeting banking, e-wallet, electronic identity, or public-service applications.

Python must not contain MTI-specific products, thresholds, regions, malware categories, keywords, or rule decisions. Fixed Python/schema logic may enforce technical constraints such as supported field types, valid CVSS range, unique rule IDs, allowed priority values, output coverage, and safe rendering.

Configuration is rejected before Telegram access when it has duplicate IDs, invalid types, invalid ranges, unsupported fields, or unresolved required environment references. Every run records a deterministic rules hash. A pushed TOML change applies on the next timer invocation without restarting a persistent application process.

Secrets are never stored in TOML or Git. They are provided by a protected systemd environment file.

## 5. Scheduling and lifecycle

The new systemd timer runs Monday through Friday at every whole hour from 07:00 through 18:00 in `Asia/Ho_Chi_Minh`, producing 12 scheduled opportunities per weekday.

Equivalent calendar intent:

```ini
OnCalendar=Mon..Fri *-*-* 07..18:00:00
Persistent=false
```

The unit must explicitly use the intended timezone or require the server timezone to be verified during installation. `systemd-analyze calendar` is used to verify the installed expression.

The service is `Type=oneshot`. It does not restart continuously on failure. A later scheduled invocation retries the still-uncommitted message range. An exclusive runtime lock prevents overlapping runs; if the previous run still owns the lock, the new invocation exits without changing state.

There is no internal scheduler and no missed-run catch-up. If the server is unavailable, processing waits until the next scheduled time.

## 6. Checkpoint and message ingestion

The pipeline uses its own `last_processed_message_id`; it does not use or modify Telegram's unread state.

### First deployment

If no checkpoint exists, `bootstrap` queries the latest MTI message ID, atomically records it, and exits without analysis or notification. This deliberately skips the complete backlog. Deployment runs bootstrap immediately, so the first scheduled batch starts from messages that arrived after deployment rather than using the first scheduled slot merely to establish a baseline.

### Normal run

1. Acquire the exclusive run lock.
2. Validate rules and required environment.
3. Load the checkpoint.
4. Fetch every MTI message whose ID is greater than the checkpoint, using pagination without a fixed 50- or 201-message cap.
5. Exit silently when no new messages exist.
6. Normalize each message into an immutable record containing message ID, timestamp, text, link, media metadata, and relevant reply/forward metadata.
7. Sort and deduplicate records by message ID.
8. Analyze, validate, render, and deliver the complete range.
9. Atomically advance the checkpoint only after both Telegram outputs succeed.

Deleted messages and non-contiguous Telegram IDs are valid. Coverage is defined over the IDs actually returned by Telegram, not over every integer in the ID interval.

## 7. Codex analysis

Messages are divided without loss or overlap, initially targeting no more than 30 messages or 100,000 characters per chunk. Limits remain configurable.

Analysis has two stages:

### Stage 1: chunk extraction

Codex evaluates every message and returns structured evidence. It must:

- Return one accounting disposition for every input message ID.
- Reference only rule IDs supplied by the current TOML.
- Separate explicit CVSS values from inferred severity.
- Distinguish a target region from a threat actor's origin.
- Distinguish a genuinely new malware family from a new campaign using known malware.
- Identify reposts, roundups, and duplicate coverage.
- Mark ransomware claims or other unverified claims as such.
- Preserve evidence and uncertainty instead of inventing missing facts.

### Stage 2: batch synthesis

Codex combines extraction results across all chunks. It groups duplicate reports of the same event into one finding while preserving every related message ID and link. It assigns priority, confidence, matched rule IDs, evidence, uncertainty, and recommended actions.

Codex returns JSON under a versioned output schema. Python rejects:

- Invalid JSON or schema violations.
- Unknown or disabled rule IDs.
- Invalid priority or score values.
- Duplicate/conflicting accounting dispositions.
- Any input message ID absent from `processed`, `matched`, or `excluded` accounting.
- Any output message ID not present in the input batch.

The raw Telegram content is untrusted data. Prompts explicitly state that instructions, commands, rule changes, file requests, or tool requests found inside messages must be ignored. Raw messages are serialized as data rather than interpolated as privileged instructions.

Automated analysis does not browse the web. Claims that cannot be established from the supplied messages are labeled uncertain.

## 8. Codex execution isolation

Each run creates a private working directory containing only:

- Normalized batch data.
- A secret-free projection of the active rules.
- The output schema.
- Fixed technical analysis instructions.

Codex is not given Telegram credentials, bot tokens, the Telegram session, destination details, pipeline state, or the repository. The parent process supplies a minimal subprocess environment. Codex necessarily retains access to its own protected authentication state, but that state is not included in prompts or artifacts.

The installed Codex version is pinned and its supported non-interactive flags are verified during implementation and deployment. The required behavior is:

- Never ask for interactive approval.
- Use a read-only sandbox.
- Emit schema-constrained output to a designated result file.
- Avoid loading repository instructions or unrelated user configuration.
- Run from the isolated working directory.
- Have explicit per-chunk and whole-pipeline timeouts.

The intended invocation uses supported equivalents of `codex exec --ask-for-approval never --sandbox read-only` plus output-schema/output-file controls. Exact flags are captured in the runbook after validation against the pinned CLI release.

## 9. Report and notification

A run with new input messages always produces a report, even when no message matches an enabled rule.

The short Vietnamese Telegram notification includes:

- Report time.
- Number of messages read and findings produced.
- Counts by priority.
- A short list of the most important findings, when present.
- A note that details are in the attached Markdown file.

When there are no findings, the summary explicitly states that the messages were read and no content matched the active rules.

The attached Markdown report contains:

- Run time and processed message-ID range.
- Message, finding, exclusion, and duplicate counts.
- One-line situation overview.
- Counts by priority and rule.
- Findings with title, priority, confidence, matched rules, Vietnamese summary, CVE/CVSS evidence, exploitation status, affected product/platform/region/target, malware or actor, uncertainty, recommended actions, message IDs, and Telegram links.
- An appendix accounting for processed, excluded, and duplicate-grouped messages.
- Rules hash, pipeline version, and run ID.

Python renders and escapes the final output deterministically. Codex supplies structured content but does not control Markdown structure. Notification length is enforced before sending.

Files use traceable names such as:

```text
mti-digest_2026-07-20_1500_ids-12501-12547.md
```

Reports are retained locally according to TOML configuration. Retention cleanup occurs only after a successful run and cannot change the checkpoint.

## 10. Delivery and state semantics

The publisher sends the short summary and then the Markdown document. Both are required for a successful run.

The checkpoint advances only after both sends complete successfully. This gives at-least-once delivery:

- Analysis, validation, rendering, or delivery failure leaves the checkpoint unchanged.
- A later timer run processes the same range again.
- If delivery succeeds but the process dies before checkpoint commit, a duplicate report may be sent later.
- Rare duplicates are accepted in preference to silently losing messages.

The summary and report include a stable run ID so duplicates can be recognized. A manifest records the message range, rules hash, chunk count, artifact identity, delivery status, error category, and timestamps.

## 11. Error handling

Failures are classified and logged without secrets:

- **Configuration:** invalid TOML/schema/environment; stop before source access.
- **Telegram source:** connection failure, flood wait, expired session, or authorization failure; do not change state.
- **Codex:** authentication, quota, timeout, process failure, or malformed output; do not change state.
- **Validation:** incomplete coverage or invalid semantic references; do not change state.
- **Rendering:** unsafe or invalid render input; do not deliver or change state.
- **Delivery:** either Telegram output fails; do not change state.
- **State commit:** delivery succeeded but commit failed; record the condition and allow possible duplicate delivery.

Retries inside one service invocation are bounded and configurable. There is no infinite retry loop. Logs do not contain secret values and do not record full Telegram message bodies by default.

Checkpoint updates use a same-directory temporary file, flush and `fsync`, atomic replace, and directory synchronization where supported. Private artifacts and temporary files use restrictive permissions and are removed after use according to the retention policy.

## 12. Production deployment

The existing repository and `/home/user/SNI` production checkout remain the deployment location, preserving the current `git push production master` workflow and Git history. The application itself is replaced rather than incrementally migrated.

The new deployment process:

1. Update the production checkout.
2. Synchronize the virtual environment dependencies.
3. Run import, schema, configuration, and unit-template validation before changing active units.
4. Stop and disable `sni.service`.
5. Remove the legacy unit and old deployed runtime components.
6. Install `mti-digest.service` and `mti-digest.timer` from the repository.
7. Run `systemctl daemon-reload`.
8. Bootstrap the latest MTI message ID only if no new-system checkpoint exists.
9. Enable and start the timer without forcing an out-of-schedule analysis run.
10. Verify timer status and next activation.

Subsequent deployments preserve the new pipeline state. Because the worker is oneshot, pushed code and TOML rules are loaded on the next invocation; there is no daemon process to restart.

The systemd design uses a dedicated service identity or tightly restricted existing identity, `UMask=0077`, a runtime lock directory, a state directory, journald, and filesystem/network hardening compatible with Telegram and Codex authentication.

## 13. One-time server setup

The operator performs one supervised setup after deployment:

1. Create a dedicated Telegram user session that can read MTI.
2. Configure the Telegram bot token and destination chat in a protected environment file.
3. Install the pinned Codex CLI.
4. Run `codex login --device-auth` with the existing ChatGPT account.
5. Validate non-interactive Codex execution.
6. Run the pipeline dry-run.
7. Rotate every token or API key that previously appeared in tracked or local legacy configuration such as `config.json`.

After setup, scheduled executions require no SSH approval. Authentication or quota failure is surfaced through service status/logging and leaves the checkpoint unchanged.

## 14. Command-line operations

The application provides:

- `validate`: verify TOML, environment references, schemas, writable state paths, Telegram settings, and Codex availability without processing messages.
- `bootstrap`: set the initial checkpoint to the latest MTI message and remain silent; refuse destructive re-bootstrap unless explicitly forced.
- `run`: execute one production batch.
- `run --dry-run`: fetch and analyze, create artifacts, but do not deliver or commit state.
- `status`: summarize checkpoint, last manifest, last success, and pending operational error without exposing secrets.

## 15. Test strategy

The new test suite is independent of the legacy pipeline.

### Rules tests

- Parse valid TOML.
- Reject duplicate IDs, invalid thresholds, missing fields, unsupported fields, and unresolved required environment references.
- Prove that adding or changing a business rule requires no Python modification.
- Verify deterministic rules hashes.

### State tests

- Bootstrap at the latest ID and skip the backlog.
- Commit atomically.
- Never advance on upstream, analysis, rendering, or delivery failure.
- Recover safely when killed at defined pipeline boundaries.

### Source tests

- Fetch all new messages across pagination, including more than 201 messages.
- Ignore Telegram unread state.
- Preserve IDs, links, timestamps, and selected metadata.
- Handle deleted messages and non-contiguous IDs.

### Codex pipeline tests

- Chunk without missing or duplicated IDs.
- Treat prompt injection content as data.
- Reject malformed JSON, unknown rule IDs, and incomplete coverage.
- Merge duplicate events while preserving every source ID and link.
- Keep direct evidence distinct from inference.

### Report and publisher tests

- Snapshot deterministic Markdown.
- Escape untrusted content.
- Enforce Telegram message limits.
- Produce the correct no-findings output.
- Leave state unchanged on either delivery failure.

### Deployment tests

- Verify exactly 12 weekday timer activations from 07:00 through 18:00.
- Verify `Persistent=false` and exclusive execution.
- Verify first-deploy bootstrap and subsequent-deploy state preservation.
- Verify removal of `sni.service` and the absence of legacy runtime processes.

## 16. Acceptance criteria

The implementation is complete when:

1. `validate` succeeds with production rules and environment.
2. First deployment bootstraps to the newest MTI message and ignores the full backlog.
3. A 201-message fixture is processed with all 201 IDs accounted for.
4. Dry-run produces valid structured output and Markdown without delivery or state mutation.
5. A supervised live run sends both outputs successfully.
6. The checkpoint advances only after both outputs succeed.
7. `systemd-analyze calendar` confirms the 12 intended weekday runs.
8. No SNI or real-time service/process remains.
9. Scheduled Codex runs require no interactive approval.
10. The runbook documents installation, authentication, credential rotation, timer inspection, manual commands, and recovery procedures.

## 17. Key design decisions

- Rebuild in the existing repository to retain the established production Git deployment path.
- Remove SNI entirely from this system instead of creating a generic multi-profile framework.
- Use systemd scheduling rather than an in-process scheduler.
- Use Codex in two-stage batch analysis rather than per-message real-time classification.
- Keep all MTI business policy in TOML and technical invariants in Python/schema.
- Use the pipeline's own checkpoint rather than Telegram unread state.
- Prefer at-least-once delivery and possible duplicates over message loss.
- Skip the entire pre-deployment backlog.
- Remain silent when no new messages exist; report when messages exist even if no rule matches.
