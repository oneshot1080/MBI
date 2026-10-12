# MTI Focus Incidents and Database Summary

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

## Objective

Make MTI an admin-console-managed intelligence workflow. Normal collection batches must classify and persist incidents but must not synthesize reports or send Telegram messages. A deterministic daily summary, generated from persisted incidents without an LLM, gives operators one consolidated view. Focus rules make high-interest release events, beginning with Microsoft Patch Tuesday and vendor advisories, deduplicate into one incident with revisions and source evidence.

## Scope

This change applies only to profile `mti`.

It includes:

- no external Telegram delivery from normal MTI batches;
- an automatic daily incident-summary artifact at 13:00 Asia/Ho_Chi_Minh;
- a manual Admin Console operation that creates the same type of artifact;
- focus and exclusive rule semantics;
- MTI focus rules for Microsoft Patch Tuesday and vendor security advisories;
- incident API/UI support for focus visibility, source links, and revisions.

It excludes:

- changes to SNI business logic, schemas, or its delivery behaviour;
- arbitrary per-profile pipeline extensions;
- an LLM in the summary path;
- any Telegram summary or notification delivery.

## Invariants

1. A normal MTI batch continues to fetch, extract with the configured analyzer, validate, resolve incidents, atomically persist state, and advance its checkpoint.
2. A normal MTI batch does not render a batch report, enqueue an outbox item, invoke a publisher, or call synthesis.
3. An incident summary reads persisted state only. It never calls the source adapter, analyzer, publisher, or checkpoint store mutator.
4. MTI and SNI retain independent runtime paths, profiles, prompts, schemas, rules, and service units.
5. Rule priority remains the security severity input. Attention is separate and must not inflate severity.

## Configuration

### Batch reporting

`config/profiles/mti/pipeline.toml` gains `emit_batch_report = false`. The loader defaults this setting to `true` for existing profiles, so SNI behaviour remains unchanged unless its own configuration opts out.

### Incident summary

`config/profiles/mti/incidents.toml` gains an `incidents.summary` section:

```toml
[incidents.summary]
enabled = true
daily_at = "13:00"
destination = "admin_console"
```

`destination` has one supported value in this release: `admin_console`. The configuration is still explicit so a later delivery channel is a deliberate new feature rather than an implicit side effect.

The scheduled window is `[13:00 previous day, 13:00 current day)`, interpreted in the profile timezone. The manual operation uses `[13:00 previous day, now)` in the same timezone.

### Focus rules

Every rule gains optional fields:

- `attention = "standard" | "focus"`, default `standard`;
- `exclusive = true | false`, default `false`.

`exclusive = true` is valid only for focus rules. An exclusive focus rule owns the incident created for a matching observation. Other matched rules remain evidence on that incident but do not create competing incident cards.

MTI extraction metadata exposes `release_cycle` and `advisory_id` for use only in `identity_by_rule`; no global event taxonomy is introduced.

Initial focus rules:

- `microsoft-patch-tuesday`: focus, exclusive, TTL 72 hours, identity field `release_cycle`; canonical value is `microsoft:patch-tuesday:YYYY-MM`.
- `vendor-security-advisory`: focus, exclusive, identity `vendor + advisory_id` or `vendor + CVE`; dedup is skipped if neither stable identifier is present.

Authoritative vendor, CISA, and government sources become confirmations/revisions when they match an existing focus incident. New CVEs, affected products, and exploitation state are material changes.

## Incident resolution

Before independent per-rule resolution, the resolver determines an owner:

1. If no exclusive focus rule matches, retain the current independent rule-owned resolution.
2. If one exclusive focus rule matches, resolve only that rule as the incident owner.
3. If several exclusive focus rules match, select highest security priority, then lexical rule ID as a deterministic tie-breaker.

The stored observation retains all matched rule IDs and their evidence. Existing non-focus rule behaviour is unchanged.

## Summary generation

A dedicated application use case reads the profile operational store and produces deterministic Markdown. It contains:

1. reporting window and generation timestamp;
2. totals for new incidents and revisions;
3. a focus section first;
4. remaining incidents grouped by severity and matched rules;
5. source Telegram URLs and material revisions for every listed incident.

Scheduled and manual reports are separate immutable artifacts. Their filename includes profile ID, time window, and invocation kind, avoiding overwrite of audit history.

## Operations and deployment

The CLI gets a read-model-based summary command. The Operations registry exposes it as `generate-incident-summary`, with local-artifact risk and no confirmation requirement.

The systemd compiler creates `mbi-mti-incident-summary.service` and `mbi-mti-incident-summary.timer` only when summary is enabled. The timer runs at 13:00 in the profile timezone. Its service has the same constrained runtime identity and writable report directory as the MTI service, but its command only reads the MTI SQLite database and writes one report artifact.

The deployment compiler manages and removes the summary units deterministically when the configuration changes.

## Admin Console and API

The incident read model adds focus status and source/revision data required by the card detail. The existing cursor pagination contract remains unchanged: 12 cards per page, opaque cursor, exact filtered total, and UTC time filters.

The UI adds:

- a focus badge;
- a `focus only` filter that resets the cursor;
- source Telegram links and revisions on the incident detail/card;
- the manual summary operation in Operations;
- generated summary artifacts in Reports.

## Error handling

- Invalid summary or rule configuration fails profile validation and deployment; active units remain unchanged.
- A scheduled summary failure does not alter incident, observation, checkpoint, or outbox state; systemd records the failure for retry/inspection.
- A manually generated summary reports its job failure in Admin Console and audit logs.
- Missing focus identity produces an ordinary non-deduplicated incident, never a guessed merge.

## Verification

Targeted tests prove:

- MTI batch commits incidents/checkpoint without renderer, outbox, publisher, or synthesize invocation;
- SNI keeps its current batch delivery behaviour;
- focus ownership, tie-breaking, TTL, material revisions, and missing-identity safety;
- summary window boundaries and deterministic Markdown from a fixed SQLite fixture;
- compiler output includes/removes summary units based on MTI configuration;
- operation/API/UI focus filtering and manual summary job;
- existing cursor pagination and profile-isolation tests remain green.

Production verification is limited to configuration validation, timer inspection, one manual summary run, and checking that no Telegram delivery occurs.
