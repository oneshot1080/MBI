"""Validated one-shot import of legacy filesystem state into SQLite."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

from mbi.adapters.state.checkpoint import FilesystemCheckpointRepository
from mbi.adapters.state.manifest import FilesystemRunManifestRepository
from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
from mbi.domain.models import Checkpoint, RunManifest
from mbi.errors import StateError

_RUN_LOCK_NAME = "run.lock"
_STATE_FILE_NAME = "state.json"
_MANIFEST_DIRECTORY = "manifests"

_MIGRATABLE_DECISION_KINDS = frozenset(
    {
        "new_incident",
        "material_update",
        "duplicate_observation",
        "authoritative_confirmation",
        "uncertain",
        "excluded",
    }
)



@dataclass(frozen=True, slots=True)
class MigrationResult:
    checkpoint: int
    manifest_count: int
    source_hash: str
    database_path: Path


@dataclass(frozen=True, slots=True)
class RuleStateBackfillResult:
    updated: int
    skipped: int
    database_path: Path
    dry_run: bool


@dataclass(frozen=True, slots=True)
class _SourceState:
    checkpoint: Checkpoint
    manifests: tuple[RunManifest, ...]
    digest: str


def migrate_filesystem_state(source_dir: Path, target: Path) -> MigrationResult:
    """Import legacy checkpoint and manifests once; the source is never mutated."""
    source = Path(source_dir)
    target = Path(target)
    _refuse_active_run_lock(source)
    if target.exists():
        raise StateError(f"{target} already exists; legacy state is already migrated")
    staged = target.with_name(f"{target.name}.migrating")
    snapshot = _read_source(source)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        staged.unlink(missing_ok=True)
        _import(snapshot, staged)
        _verify_staged(staged, snapshot)
        staged.replace(target)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    return MigrationResult(
        checkpoint=snapshot.checkpoint.last_processed_message_id,
        manifest_count=len(snapshot.manifests),
        source_hash=snapshot.digest,
        database_path=target,
    )


def backfill_rule_state(database: Path, *, dry_run: bool = False, _ensure_schema: bool = True) -> RuleStateBackfillResult:
    """Backfill rule-scoped TTL state from durable observation provenance.

    Old rows without matched rule IDs are deliberately skipped: the migration
    cannot invent a historical policy assignment. The operation is idempotent
    and upgrades a v1 database before reading it.
    """
    database = Path(database)
    if _ensure_schema:
        SQLiteOperationalStore(database).initialize()
    connection = sqlite3.connect(database)
    updated = skipped = 0
    try:
        if not dry_run:
            connection.execute("BEGIN IMMEDIATE")
        legacy_runs = []
        for (payload_json,) in connection.execute("SELECT payload_json FROM runs").fetchall():
            try:
                payload = json.loads(payload_json)
                if payload.get("rules_hash"):
                    legacy_runs.append(payload)
                    if not dry_run:
                        connection.execute(
                            "INSERT OR IGNORE INTO rule_policy_snapshots(policy_hash, payload_json) VALUES (?, ?)",
                            (payload["rules_hash"], json.dumps({"rules_hash": payload["rules_hash"], "legacy": True}, sort_keys=True)),
                        )
            except (TypeError, json.JSONDecodeError):
                continue
        rows = connection.execute(
            """SELECT observations.message_id, observations.incident_id,
                      observations.features_json, observations.decision,
                      observations.audit_json, incidents.first_seen_at, incidents.last_seen_at
               FROM observations LEFT JOIN incidents ON incidents.incident_id = observations.incident_id"""
        ).fetchall()
        for message_id, incident_id, features_json, decision_kind, audit_json, first_seen, last_seen in rows:
            if incident_id is None or not first_seen or not last_seen:
                skipped += 1
                continue
            try:
                payload = json.loads(features_json)
                rule_ids = tuple(dict.fromkeys(payload.get("matched_rule_ids", ())))
            except (TypeError, json.JSONDecodeError):
                rule_ids = ()
            if not rule_ids:
                skipped += 1
                continue
            timestamp = payload.get("event_time")
            if not isinstance(timestamp, str) or not timestamp.strip():
                skipped += 1
                continue
            identity_by_rule = payload.get("identity_by_rule", {})
            if not isinstance(identity_by_rule, dict):
                identity_by_rule = {}
            for rule_id in rule_ids:
                identity = identity_by_rule.get(str(rule_id), {})
                if not isinstance(identity, dict) or not identity:
                    skipped += 1
                    continue
                if not dry_run:
                    connection.execute(
                        """INSERT INTO incident_rule_state
                           (incident_id, rule_id, first_seen_at, last_seen_at, identity_json)
                           VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(incident_id, rule_id) DO UPDATE SET
                           first_seen_at=MIN(first_seen_at, excluded.first_seen_at),
                           last_seen_at=MAX(last_seen_at, excluded.last_seen_at),
                           identity_json=CASE WHEN excluded.identity_json != '{}' THEN excluded.identity_json ELSE identity_json END""",
                        (incident_id, str(rule_id), timestamp, timestamp, json.dumps(identity, sort_keys=True)),
                    )
                updated += 1
            policy_hash = None
            try:
                audit = json.loads(audit_json)
                policy_hash = audit.get("policy_hash") if isinstance(audit, dict) else None
            except (TypeError, json.JSONDecodeError):
                pass
            if not policy_hash:
                for run in legacy_runs:
                    if run.get("message_id_min") is not None and run.get("message_id_max") is not None and run["message_id_min"] <= message_id <= run["message_id_max"]:
                        policy_hash = str(run["rules_hash"])
                        break
            if policy_hash:
                snapshot = connection.execute(
                    "SELECT 1 FROM rule_policy_snapshots WHERE policy_hash = ?", (policy_hash,)
                ).fetchone()
                if snapshot is not None and not dry_run:
                    for rule_id in rule_ids:
                        connection.execute(
                            """INSERT OR IGNORE INTO observation_rule_decisions
                               (message_id, rule_id, incident_id, policy_hash, decision_kind, reason_codes_json)
                               VALUES (?, ?, ?, ?, ?, ?)""",
                            (message_id, str(rule_id), incident_id, policy_hash,
                             str(decision_kind) if decision_kind in _MIGRATABLE_DECISION_KINDS else "uncertain",
                             "[\"legacy_backfill\"]"),
                        )
        if not dry_run:
            connection.commit()
    except sqlite3.Error as error:
        connection.rollback()
        raise StateError(f"rule state backfill failed: {error}") from error
    finally:
        connection.close()
    return RuleStateBackfillResult(updated, skipped, database, dry_run)


def _refuse_active_run_lock(source: Path) -> None:
    lock_path = source / _RUN_LOCK_NAME
    if not lock_path.exists():
        return
    lock = FileLock(lock_path, timeout=0)
    try:
        lock.acquire()
    except Timeout as error:
        raise StateError(
            f"pipeline is already running; refusing migration while {lock_path} is locked"
        ) from error
    lock.release()


def _read_source(source: Path) -> _SourceState:
    state_path = source / _STATE_FILE_NAME
    checkpoint_repository = FilesystemCheckpointRepository(source)
    try:
        checkpoint = checkpoint_repository.load()
    except StateError as error:
        raise StateError(f"legacy checkpoint {state_path} is not valid state JSON") from error
    if checkpoint is None:
        raise StateError(f"legacy checkpoint {state_path} is missing")

    manifest_repository = FilesystemRunManifestRepository(source)
    manifests: list[RunManifest] = []
    for path in sorted((source / _MANIFEST_DIRECTORY).glob("*.json")):
        try:
            manifest = manifest_repository.load(path.stem)
        except StateError as error:
            raise StateError(
                f"migration validation failed: invalid legacy manifest {path}"
            ) from error
        if manifest is None:
            raise StateError(
                f"migration validation failed: legacy manifest {path} disappeared mid-read"
            )
        manifests.append(manifest)

    immutable_manifests = tuple(manifests)
    return _SourceState(
        checkpoint=checkpoint,
        manifests=immutable_manifests,
        digest=_expected_digest(checkpoint, immutable_manifests),
    )


def _expected_digest(checkpoint: Checkpoint, manifests: tuple[RunManifest, ...]) -> str:
    return _canonical_digest(
        checkpoint.last_processed_message_id,
        [_manifest_payload(manifest) for manifest in manifests],
    )


def _canonical_digest(checkpoint_id: int, manifest_payloads: list[dict[str, Any]]) -> str:
    material = {
        "checkpoint": {"last_processed_message_id": checkpoint_id},
        "manifests": manifest_payloads,
    }
    canonical = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise StateError("timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _manifest_payload(manifest: RunManifest) -> dict[str, Any]:
    return {
        "run_id": manifest.run_id,
        "started_at": _timestamp(manifest.started_at),
        "completed_at": (_timestamp(manifest.completed_at) if manifest.completed_at else None),
        "rules_hash": manifest.rules_hash,
        "message_count": manifest.message_count,
        "status": manifest.status,
        "message_id_min": manifest.message_id_min,
        "message_id_max": manifest.message_id_max,
        "chunk_count": manifest.chunk_count,
        "artifact_id": manifest.artifact_id,
        "delivery_state": manifest.delivery_state,
        "summary_message_id": manifest.summary_message_id,
        "document_message_id": manifest.document_message_id,
        "error_category": manifest.error_category,
        "error_detail": manifest.error_detail,
        "telemetry": {
            "codex_invocations": manifest.telemetry.codex_invocations,
            "analysis_attempts": manifest.telemetry.analysis_attempts,
            "prompt_bytes": manifest.telemetry.prompt_bytes,
            "input_bytes": manifest.telemetry.input_bytes,
            "rules_bytes": manifest.telemetry.rules_bytes,
            "schema_bytes": manifest.telemetry.schema_bytes,
            "bytes_out": manifest.telemetry.bytes_out,
            "gatekeeper_evaluated": manifest.telemetry.gatekeeper_evaluated,
            "gatekeeper_filtered": manifest.telemetry.gatekeeper_filtered,
            "gatekeeper_hard_passed": manifest.telemetry.gatekeeper_hard_passed,
            "duration_ms": manifest.telemetry.duration_ms,
        },
    }


def _import(snapshot: _SourceState, staged: Path) -> None:
    store = SQLiteOperationalStore(staged)
    store.initialize()
    with store.transaction() as unit_of_work:
        unit_of_work.checkpoints.put(snapshot.checkpoint)
        for manifest in snapshot.manifests:
            unit_of_work.runs.put(manifest)
        unit_of_work.commit()


def _verify_staged(staged: Path, snapshot: _SourceState) -> None:
    connection = sqlite3.connect(staged)
    try:
        checkpoint_rows = connection.execute(
            "SELECT message_id FROM checkpoint WHERE singleton = 1"
        ).fetchall()
        manifest_rows = connection.execute(
            "SELECT payload_json FROM runs ORDER BY run_id ASC"
        ).fetchall()
    finally:
        connection.close()

    problems: list[str] = []
    if len(checkpoint_rows) != 1:
        problems.append(f"checkpoint row count {len(checkpoint_rows)} != 1")
        checkpoint_id = -1
    else:
        checkpoint_id = int(checkpoint_rows[0][0])
        if checkpoint_id != snapshot.checkpoint.last_processed_message_id:
            problems.append(
                f"checkpoint value {checkpoint_id}"
                f" != {snapshot.checkpoint.last_processed_message_id}"
            )
    stored_payloads = [json.loads(row[0]) for row in manifest_rows]
    if len(stored_payloads) != len(snapshot.manifests):
        problems.append(f"manifest row count {len(stored_payloads)} != {len(snapshot.manifests)}")
    if _canonical_digest(checkpoint_id, stored_payloads) != snapshot.digest:
        problems.append("canonical payload hash mismatch")
    if problems:
        raise StateError(f"migration validation failed: {'; '.join(problems)}")
