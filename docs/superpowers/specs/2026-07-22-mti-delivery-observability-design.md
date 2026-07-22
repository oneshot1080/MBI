# MTI Delivery Observability Design

## Goal

Make a failed production delivery diagnosable without exposing Telegram
credentials or message content, and provide a controlled end-to-end delivery
probe that never changes the source checkpoint.

## Current failure

The 17:13 run sent its Telegram summary but failed with the generic error
`digest pipeline failed`. The checkpoint remained at `192329`, so an automatic
retry could send the summary again. The existing lifecycle manifest records an
error category but not a safe failure reason.

## Selected design

1. Preserve the exception category and an allowlisted, secret-free diagnostic
   in the lifecycle manifest and service output. The diagnostic contains only
   the exception class and a bounded message after token redaction; it never
   includes the bot token, API hash, Telegram session path, message text, or
   Codex prompt/output.
2. Build Telegram multipart attachments with an explicit `aiohttp.FormData`
   payload. This removes ambiguity in the document upload boundary and makes
   the payload testable without contacting Telegram.
3. Add a `probe-delivery` CLI command. It sends one clearly labelled probe
   summary and a tiny Markdown attachment to the configured destination chat.
   It does not fetch source messages, does not create a pipeline manifest, and
   never reads or writes the checkpoint. It is manual-only: deploy hooks and
   the scheduled timer never invoke it.
4. Add tests for safe diagnostic redaction, multipart document construction,
   and the no-checkpoint semantics of the probe command. The production
   runbook will require a manual probe after changes to delivery code and
   before the timer is re-enabled.

## Rejected alternatives

- Automatically sending a probe on every deployment would validate the remote
  API boundary but would create unwanted messages in the destination chat.
- Logging complete exception text would make diagnosis easier but could expose
  credentials or untrusted Telegram content.
- Treating a sent summary as a completed run would suppress duplicates but
  would lose the required Markdown audit attachment.

## Success criteria

- A delivery failure has a stable category and a safe, actionable diagnostic.
- A document upload is constructed as multipart form data and covered by unit
  tests.
- A manual probe confirms both Telegram messages without changing
  `/var/lib/mti-digest/state.json`.
- The scheduled service resumes only after a successful probe and its next
  normal run can commit the checkpoint.
