# MTI refactor characterization baseline

Originally captured on 2026-07-29 from commit `0c24331ea2a5498eacd47dfd695377fe945026b8`; operational paths, generated units, and config hashes were updated on 2026-08-02 for the realtime production plan.

## Runtime and dependency snapshot

- Python: `3.12.12`
- pytest: `9.0.3`
- pytest-asyncio: `1.3.0`
- aiohttp: `3.13.5`
- filelock: `3.31.1`
- jsonschema: `4.26.0`
- telethon: `1.43.2`
- tzdata: `2026.3`
- Config bundle hash: `9755cfa10c97e4a829570184b11c1b6b043c977b1b98451af09fa804ccc02776`
- `config/production.toml` SHA-256: `B259C5630DD98C48822B27DB34E7FD529DAF3B63F1501CF4293907B6E441B2A4`
- `config/mti_digest_rules.toml` SHA-256: `FFD5509FBF413E07CC297B8DD8EAF39BF36E21D4F5DE9630F77E26C471CEECE3`

With the required provider environment loaded, the bundle hash is reproducible with `uv run python -c "from pathlib import Path; from mti_digest.configuration import load_production_config; print(load_production_config(Path('config/production.toml')).bundle_hash)"`. The algorithm parses the root and each declared `includes` entry with TOML, preserves declared include order, records each include as `{"path": path.name, "content": content}`, serializes `{"root": root, "includes": [...]}` with `json.dumps(..., sort_keys=True, separators=(',', ':'), ensure_ascii=True)`, then SHA-256 hashes the UTF-8 bytes. Include paths resolve relative to the root config directory, must remain beneath it, and duplicate include paths are rejected.

## Operational surface

Production Python entrypoint: `python -m mti_digest` (`mti_digest/__main__.py`). Its commands are `validate`, `bootstrap`, `run`, `probe-delivery`, `compile-deployment`, `realtime`, and `status`; `run` additionally supports `--dry-run`.

The tracked production helpers are `scripts/analyze_recent_mti.py`, `scripts/check_production_readiness.py`, `scripts/export_unread_mti.py`, `scripts/rebase_recent_mti.py`, and `scripts/setup_telegram_session.py`.

The production service entrypoints are:

- Overnight batch: `/var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest run --config /var/lib/mti-digest/runtime/config/production.toml`
- Realtime listener: `/var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest realtime --config /var/lib/mti-digest/runtime/config/production.toml`

The production calendars are Monday through Friday at 07:00 for the overnight backlog batch, 08:00 for catch-up and listener start, and 19:00 for graceful flush and listener stop, all in `Asia/Ho_Chi_Minh`. From 08:00 to 19:00 the listener dispatches microbatches every `micro_batch_interval_minutes` (currently 10).

## Generated systemd units

The tracked generated baseline is exactly the six files under `systemd/`: overnight service/timer, realtime listener/start timer, and realtime stop service/timer. `SystemdCompiler` compiles these files from `config/production.toml`; byte-for-byte drift is a test failure. Services run as `mti-digest:mti-digest`, own `/var/lib/mti-digest` through `StateDirectory=mti-digest`, use `UMask=0077`, `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=tmpfs`, and `TimeoutStartSec=55min`. Runtime services set `HOME=/var/lib/mti-digest`, `CODEX_HOME=/var/lib/mti-digest/codex-runtime`, and `PYTHONPATH=/var/lib/mti-digest/runtime`.

## State and manifest schema

The state file is `state.json` with required fields `last_processed_message_id` (non-negative integer checkpoint) and `updated_at` (timezone-aware timestamp). State commits are atomic and cannot regress the checkpoint.

Each manifest is `<run_id>.json` under `manifests/` and contains `run_id`, `started_at`, `completed_at`, `rules_hash`, `message_count`, `status`, `message_id_min`, `message_id_max`, `chunk_count`, `artifact_id`, `delivery_state`, `summary_message_id`, `document_message_id`, `error_category`, and `error_detail`. The observed lifecycle statuses are `started`, `no_new_messages`, `analyzed`, `rendered`, `summary_sent`, `delivered`, `committed`, `delivered_uncommitted`, `failed`, and `dry_run`.

## Characterized behavior

The acceptance suite covers an empty batch, a 201-message batch with exactly-once extraction accounting, analyzer failure, invalid LLM accounting, summary success followed by document failure, successful delivery followed by commit failure and retry, successful delivery and commit, zero-findings delivery, duplicate handling, and prompt-injection-as-data handling.

The architecture suite records that domain/application code does not import adapters or deployment, and adapters do not import application or deployment. The operations suite records the CLI command surface and installed service command.

The following outputs are permitted to change during the refactor: run IDs, timestamps, report filenames whose IDs/timestamps derive from input, temporary run directories, and dependency patch versions. The following are production invariants: checkpoint advances only after delivery and commit; empty input leaves the checkpoint unchanged; failed analysis/validation/document delivery leaves the checkpoint unchanged; commit failure after delivery is visible as `delivered_uncommitted`; message IDs are accounted once; checked-in units equal compiler output for the active config; and the layer dependency rules remain satisfied.
