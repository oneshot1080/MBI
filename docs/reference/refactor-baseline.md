# MTI refactor characterization baseline

Captured on 2026-07-29 from commit `0c24331ea2a5498eacd47dfd695377fe945026b8` in the `MTI` repository.

## Runtime and dependency snapshot

- Python: `3.12.12`
- pytest: `9.0.3`
- pytest-asyncio: `1.3.0`
- aiohttp: `3.13.5`
- filelock: `3.31.1`
- jsonschema: `4.26.0`
- telethon: `1.43.2`
- tzdata: `2026.3`
- Config bundle hash: `800ad48fd5c955b3b3eebac7eb45d48625028a562fb77bfacfe1b2dd5bfd1a65`
- `config/production.toml` SHA-256: `A385488F1204B0587D258AB22B60036B74666242F843727511E7BFEDE4B05E26`
- `config/mti_digest_rules.toml` SHA-256: `D8D79BD183DA59A71DAB381F77DFE2B68B31D9BD856AF5664BFC3DAD92F7F75`

The bundle hash is reproducible with `uv run python -c "from pathlib import Path; from mti_digest.configuration.loader import load_settings; print(load_settings(Path('config/production.toml')).bundle_hash)"`. The algorithm parses the root and each declared `includes` entry with TOML, preserves declared include order, records each include as `{"path": path.name, "content": content}`, serializes `{"root": root, "includes": [...]}` with `json.dumps(..., sort_keys=True, separators=(',', ':'), ensure_ascii=True)`, then SHA-256 hashes the UTF-8 bytes. Include paths resolve relative to the root config directory, must remain beneath it, and duplicate include paths are rejected.

## Operational surface

Production Python entrypoint: `python -m mti_digest` (`mti_digest/__main__.py`). Its commands are `validate`, `bootstrap`, `run`, `probe-delivery`, `compile-deployment`, `realtime`, and `status`; `run` additionally supports `--dry-run`.

The tracked production helpers are `scripts/analyze_recent_mti.py`, `scripts/check_production_readiness.py`, `scripts/export_unread_mti.py`, `scripts/rebase_recent_mti.py`, and `scripts/setup_telegram_session.py`.

The service entrypoint is:

`/var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest run --config /var/lib/mti-digest/runtime/config/mti_digest_rules.toml`

The timer calendar is `Mon..Fri *-*-* 07..18:00:00 Asia/Ho_Chi_Minh`, with `Persistent=false`, `AccuracySec=1s`, `RandomizedDelaySec=0`, and `Unit=mti-digest.service`.

## Generated systemd units

The tracked generated baseline is `systemd/mti-digest.service` and `systemd/mti-digest.timer`. The service is oneshot, runs as `mti-digest:mti-digest`, owns `/var/lib/mti-digest` through `StateDirectory=mti-digest`, uses `UMask=0077`, `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=tmpfs`, and `TimeoutStartSec=55min`. It sets `HOME=/var/lib/mti-digest`, `CODEX_HOME=/var/lib/mti-digest/codex`, and `PYTHONPATH=/var/lib/mti-digest/runtime`.

## State and manifest schema

The state file is `state.json` with required fields `last_processed_message_id` (non-negative integer checkpoint) and `updated_at` (timezone-aware timestamp). State commits are atomic and cannot regress the checkpoint.

Each manifest is `<run_id>.json` under `manifests/` and contains `run_id`, `started_at`, `completed_at`, `rules_hash`, `message_count`, `status`, `message_id_min`, `message_id_max`, `chunk_count`, `artifact_id`, `delivery_state`, `summary_message_id`, `document_message_id`, `error_category`, and `error_detail`. The observed lifecycle statuses are `started`, `no_new_messages`, `analyzed`, `rendered`, `summary_sent`, `delivered`, `committed`, `delivered_uncommitted`, `failed`, and `dry_run`.

## Characterized behavior

The acceptance suite covers an empty batch, a 201-message batch with exactly-once extraction accounting, analyzer failure, invalid LLM accounting, summary success followed by document failure, successful delivery followed by commit failure and retry, successful delivery and commit, zero-findings delivery, duplicate handling, and prompt-injection-as-data handling.

The architecture suite records that domain/application code does not import adapters or deployment, and adapters do not import application or deployment. The operations suite records the CLI command surface and installed service command.

The following outputs are permitted to change during the refactor: run IDs, timestamps, report filenames whose IDs/timestamps derive from input, temporary run directories, and dependency patch versions. The following are production invariants: checkpoint advances only after delivery and commit; empty input leaves the checkpoint unchanged; failed analysis/validation/document delivery leaves the checkpoint unchanged; commit failure after delivery is visible as `delivered_uncommitted`; message IDs are accounted once; the service/timer command and schedule remain unchanged; and the layer dependency rules remain satisfied.
