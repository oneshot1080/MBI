"""Transactional SQLite operational store adapter."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager, nullcontext
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, cast

from mti_digest.adapters.state.sqlite_schema import (
    PRAGMAS,
    SCHEMA_STATEMENTS,
    SCHEMA_VERSION,
)
from mti_digest.domain.incidents import (
    DeliveryOutboxItem,
    Incident,
    IncidentRevision,
    Observation,
    ObservationFact,
    ObservationFeatures,
)
from mti_digest.domain.models import Checkpoint, RunManifest
from mti_digest.errors import StateError

_PENDING_STATUS = "pending"
_DELIVERED_STATUS = "delivered"
_FAILED_STATUS = "failed"
_AMBIGUOUS_STATUS = "ambiguous"
_UNASSIGNED_DECISION = "unassigned"
_CANDIDATE_LIMIT = 50

ConnectionSession = Callable[[], AbstractContextManager[sqlite3.Connection]]
ConnectionOpener = Callable[[], sqlite3.Connection]


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise StateError("timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _utc_now() -> str:
    return _timestamp(datetime.now(UTC))


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _json_default(value: object) -> str:
    if isinstance(value, datetime):
        return _timestamp(value)
    raise TypeError(f"cannot serialize {type(value).__name__} to JSON")


def _json_encode(payload: object, action: str) -> str:
    try:
        return json.dumps(payload, default=_json_default)
    except TypeError as error:
        raise StateError(f"{action} JSON encoding failed: {error}") from error


def _facts_to_json(facts: tuple[ObservationFact, ...], action: str) -> str:
    return _json_encode([asdict(fact) for fact in facts], action)


def _facts_from_json(payload: str) -> tuple[ObservationFact, ...]:
    raw = json.loads(payload)
    return tuple(
        ObservationFact(
            type=fact["type"],
            value=fact["value"],
            claim_status=fact["claim_status"],
            evidence=tuple(fact["evidence"]),
        )
        for fact in raw
    )


def _raise_state_error(action: str, error: sqlite3.Error) -> StateError:
    return StateError(f"{action} failed: {error}")


class SQLiteCheckpointRepository:
    def __init__(self, session: ConnectionSession) -> None:
        self._session = session

    def load(self) -> Checkpoint | None:
        try:
            with self._session() as connection:
                row = connection.execute(
                    "SELECT message_id FROM checkpoint WHERE singleton = 1"
                ).fetchone()
        except sqlite3.Error as error:
            raise _raise_state_error("checkpoint read", error) from error
        if row is None:
            return None
        return Checkpoint(int(row[0]))

    def load_required(self) -> Checkpoint:
        checkpoint = self.load()
        if checkpoint is None:
            raise StateError("no checkpoint recorded")
        return checkpoint

    def put(self, checkpoint: Checkpoint) -> None:
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    INSERT INTO checkpoint(singleton, message_id, updated_at)
                    VALUES (1, ?, ?)
                    ON CONFLICT(singleton) DO UPDATE
                    SET message_id = excluded.message_id, updated_at = excluded.updated_at
                    """,
                    (checkpoint.last_processed_message_id, _utc_now()),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("checkpoint write", error) from error


class SQLiteRunRepository:
    def __init__(self, session: ConnectionSession) -> None:
        self._session = session

    def put(self, manifest: RunManifest) -> None:
        payload = {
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
        }
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    INSERT INTO runs(run_id, payload_json, status, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(run_id) DO UPDATE
                    SET payload_json = excluded.payload_json,
                        status = excluded.status,
                        updated_at = excluded.updated_at
                    """,
                    (
                        manifest.run_id,
                        _json_encode(payload, "run manifest"),
                        manifest.status,
                        _utc_now(),
                    ),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("run write", error) from error

    def get(self, run_id: str) -> RunManifest | None:
        try:
            with self._session() as connection:
                row = connection.execute(
                    "SELECT payload_json FROM runs WHERE run_id = ?", (run_id,)
                ).fetchone()
        except sqlite3.Error as error:
            raise _raise_state_error("run read", error) from error
        if row is None:
            return None
        payload = json.loads(row[0])
        return RunManifest(
            run_id=payload["run_id"],
            started_at=_parse_timestamp(payload["started_at"]),
            completed_at=(
                _parse_timestamp(payload["completed_at"]) if payload["completed_at"] else None
            ),
            rules_hash=payload["rules_hash"],
            message_count=payload["message_count"],
            status=payload.get("status", "started"),
            message_id_min=payload.get("message_id_min"),
            message_id_max=payload.get("message_id_max"),
            chunk_count=payload.get("chunk_count", 0),
            artifact_id=payload.get("artifact_id"),
            delivery_state=payload.get("delivery_state", "none"),
            summary_message_id=payload.get("summary_message_id"),
            document_message_id=payload.get("document_message_id"),
            error_category=payload.get("error_category"),
            error_detail=payload.get("error_detail"),
        )


class SQLiteIncidentRepository:
    def __init__(self, session: ConnectionSession) -> None:
        self._session = session

    def create(self, incident: Incident) -> None:
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    INSERT INTO incidents(
                        incident_id, event_type, first_seen_at,
                        last_seen_at, identity_json, current_facts_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        incident.incident_id,
                        incident.event_type,
                        _timestamp(incident.first_seen_at),
                        _timestamp(incident.last_seen_at),
                        _json_encode(list(incident.identity_keys), "incident identity"),
                        _facts_to_json(incident.current_facts, "incident fact"),
                    ),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("incident write", error) from error

    def get(self, incident_id: str) -> Incident | None:
        try:
            with self._session() as connection:
                row = connection.execute(
                    """
                    SELECT incident_id, event_type, first_seen_at,
                           last_seen_at, identity_json, current_facts_json
                    FROM incidents
                    WHERE incident_id = ?
                    """,
                    (incident_id,),
                ).fetchone()
        except sqlite3.Error as error:
            raise _raise_state_error("incident read", error) from error
        if row is None:
            return None
        return _incident_from_row(row)

    def candidates(self, features: ObservationFeatures, as_of: datetime) -> tuple[Incident, ...]:
        """Return deterministic candidate incidents for an observation.

        Identity matching is pushed into SQL via JSON1 over ``identity_json`` so
        no matching incident can be silently dropped by the result cap; the
        cap is applied only after matching. Ordering is
        ``last_seen_at DESC, incident_id ASC`` for determinism. Final matching
        semantics are owned by the Task 6 candidate-matching slice.
        """
        del as_of
        identity_keys = list(
            dict.fromkeys((*features.identifiers, *features.actors, *features.malware))
        )
        if not identity_keys:
            return ()
        placeholders = ", ".join("?" for _ in identity_keys)
        try:
            with self._session() as connection:
                rows = connection.execute(
                    f"""
                    SELECT incident_id, event_type, first_seen_at,
                           last_seen_at, identity_json, current_facts_json
                    FROM incidents
                    WHERE event_type = ?
                      AND EXISTS (
                          SELECT 1
                          FROM json_each(incidents.identity_json) AS identity_key
                          WHERE identity_key.value IN ({placeholders})
                      )
                    ORDER BY last_seen_at DESC, incident_id ASC
                    LIMIT ?
                    """,
                    (features.event_type, *identity_keys, _CANDIDATE_LIMIT),
                ).fetchall()
        except sqlite3.Error as error:
            raise _raise_state_error("incident candidate read", error) from error
        return tuple(_incident_from_row(row) for row in rows)

    def add_revision(self, revision: IncidentRevision) -> None:
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    INSERT INTO incident_revisions(
                        revision_id, incident_id, observed_at,
                        material_facts_json, source_message_id
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        revision.revision_id,
                        revision.incident_id,
                        _timestamp(revision.observed_at),
                        _facts_to_json(revision.material_facts, "revision fact"),
                        revision.source_message_id,
                    ),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("revision write", error) from error

    def add_observation(self, incident_id: str | None, observation: Observation) -> None:
        audit = {
            "canonical_url": observation.canonical_url,
            "content_hash": observation.content_hash,
        }
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    INSERT INTO observations(
                        message_id, incident_id, features_json, decision, audit_json
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        observation.message_id,
                        incident_id,
                        _json_encode(asdict(observation.features), "observation feature"),
                        _UNASSIGNED_DECISION,
                        _json_encode(audit, "observation audit"),
                    ),
                )
                if incident_id is not None:
                    connection.execute(
                        """
                        INSERT INTO incident_sources(
                            incident_id, message_id, canonical_url, source_role
                        )
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            incident_id,
                            observation.message_id,
                            observation.canonical_url,
                            observation.features.source_role,
                        ),
                    )
        except sqlite3.Error as error:
            raise _raise_state_error("observation write", error) from error


class SQLiteDeliveryOutboxRepository:
    def __init__(self, session: ConnectionSession) -> None:
        self._session = session

    def enqueue(self, item: DeliveryOutboxItem) -> None:
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    INSERT INTO delivery_outbox(
                        delivery_id, run_id, report_path, summary_json,
                        summary_message_id, document_message_id, status, last_error,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.delivery_id,
                        item.run_id,
                        str(item.report_path),
                        item.summary_payload,
                        item.summary_message_id,
                        item.document_message_id,
                        item.status or _PENDING_STATUS,
                        item.last_error,
                        _utc_now(),
                    ),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("outbox write", error) from error

    def get(self, delivery_id: str) -> DeliveryOutboxItem | None:
        row = self._fetch_delivery(delivery_id)
        if row is None:
            return None
        return _outbox_item_from_row(row)

    def pending(self, limit: int = 50) -> tuple[DeliveryOutboxItem, ...]:
        if limit < 1:
            raise StateError("outbox pending limit must be a positive integer")
        try:
            with self._session() as connection:
                rows = connection.execute(
                    f"""
                    SELECT {_OUTBOX_COLUMNS}
                    FROM delivery_outbox
                    WHERE status = ?
                    ORDER BY updated_at ASC, delivery_id ASC
                    LIMIT ?
                    """,
                    (_PENDING_STATUS, limit),
                ).fetchall()
        except sqlite3.Error as error:
            raise _raise_state_error("outbox pending read", error) from error
        return tuple(_outbox_item_from_row(row) for row in rows)

    def record_summary(self, delivery_id: str, message_id: int) -> None:
        self._update_delivery(
            delivery_id,
            """
            UPDATE delivery_outbox
            SET summary_message_id = ?,
                updated_at = ?,
                status = CASE
                    WHEN document_message_id IS NOT NULL THEN ?
                    ELSE status
                END
            WHERE delivery_id = ?
            """,
            (message_id, _utc_now(), _DELIVERED_STATUS, delivery_id),
            "summary record",
        )

    def record_document(self, delivery_id: str, message_id: int) -> None:
        self._update_delivery(
            delivery_id,
            """
            UPDATE delivery_outbox
            SET document_message_id = ?,
                updated_at = ?,
                status = CASE
                    WHEN summary_message_id IS NOT NULL THEN ?
                    ELSE status
                END
            WHERE delivery_id = ?
            """,
            (message_id, _utc_now(), _DELIVERED_STATUS, delivery_id),
            "document record",
        )

    def record_error(self, delivery_id: str, detail: str, *, ambiguous: bool) -> None:
        status = _AMBIGUOUS_STATUS if ambiguous else _FAILED_STATUS
        self._update_delivery(
            delivery_id,
            """
            UPDATE delivery_outbox
            SET last_error = ?, status = ?, updated_at = ?
            WHERE delivery_id = ?
            """,
            (detail, status, _utc_now(), delivery_id),
            "error record",
        )

    def _fetch_delivery(self, delivery_id: str) -> tuple[Any, ...] | None:
        try:
            with self._session() as connection:
                row = connection.execute(
                    f"""
                    SELECT {_OUTBOX_COLUMNS}
                    FROM delivery_outbox
                    WHERE delivery_id = ?
                    """,
                    (delivery_id,),
                ).fetchone()
        except sqlite3.Error as error:
            raise _raise_state_error("outbox read", error) from error
        return cast("tuple[Any, ...] | None", row)

    def _update_delivery(
        self,
        delivery_id: str,
        statement: str,
        parameters: tuple[object, ...],
        action: str,
    ) -> None:
        try:
            with self._session() as connection:
                cursor = connection.execute(statement, parameters)
                updated = cursor.rowcount
        except sqlite3.Error as error:
            raise _raise_state_error(f"outbox {action}", error) from error
        if updated != 1:
            raise StateError(f"unknown delivery id {delivery_id!r}")


_OUTBOX_COLUMNS = (
    "delivery_id, run_id, report_path, summary_json,"
    " summary_message_id, document_message_id, status, last_error"
)


def _optional_int(value: int | str | None) -> int | None:
    return None if value is None else int(value)


def _outbox_item_from_row(row: tuple[Any, ...]) -> DeliveryOutboxItem:
    return DeliveryOutboxItem(
        delivery_id=str(row[0]),
        run_id=str(row[1]),
        report_path=Path(str(row[2])),
        summary_payload=str(row[3]),
        summary_message_id=_optional_int(row[4]),
        document_message_id=_optional_int(row[5]),
        status=str(row[6]),
        last_error=row[7],
    )


def _incident_from_row(row: tuple[Any, ...]) -> Incident:
    return Incident(
        incident_id=row[0],
        event_type=row[1],
        first_seen_at=_parse_timestamp(row[2]),
        last_seen_at=_parse_timestamp(row[3]),
        identity_keys=tuple(json.loads(row[4])),
        current_facts=_facts_from_json(row[5]),
    )


class SQLiteOperationalUnitOfWork:
    """Unit of work owning one SQLite connection across all repositories.

    Finishing is asymmetric by design: ``commit`` after the unit of work is
    already finished raises, because committing twice is a caller bug, while
    ``rollback`` after finish is a no-op so context-exit cleanup stays safe.
    """

    def __init__(
        self,
        checkpoints: SQLiteCheckpointRepository,
        runs: SQLiteRunRepository,
        incidents: SQLiteIncidentRepository,
        outbox: SQLiteDeliveryOutboxRepository,
        connection: sqlite3.Connection,
    ) -> None:
        self.checkpoints = checkpoints
        self.runs = runs
        self.incidents = incidents
        self.outbox = outbox
        self._connection = connection
        self._finished = False

    def commit(self) -> None:
        if self._finished:
            raise StateError("unit of work is already finished")
        try:
            self._connection.commit()
        except sqlite3.Error as error:
            raise _raise_state_error("commit", error) from error
        self._finished = True

    def rollback(self) -> None:
        if self._finished:
            return
        try:
            self._connection.rollback()
        except sqlite3.Error as error:
            raise _raise_state_error("rollback", error) from error
        self._finished = True


class SQLiteOperationalStore:
    """SQLite-backed operational store exposing reads and transactional writes."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.checkpoints = SQLiteCheckpointRepository(self._session)
        self.runs = SQLiteRunRepository(self._session)
        self.incidents = SQLiteIncidentRepository(self._session)
        self.outbox = SQLiteDeliveryOutboxRepository(self._session)

    def initialize(self) -> None:
        try:
            with closing(self._open()) as connection:
                existing = connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                    " AND name = 'schema_metadata'"
                ).fetchone()
                if existing is not None:
                    self._verify_schema_version(connection)
                    return
                connection.execute("BEGIN IMMEDIATE")
                try:
                    for statement in SCHEMA_STATEMENTS:
                        connection.execute(statement)
                    connection.execute(
                        "INSERT INTO schema_metadata(version) VALUES (?)",
                        (SCHEMA_VERSION,),
                    )
                    connection.execute("COMMIT")
                except sqlite3.Error:
                    try:
                        connection.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    raise
        except sqlite3.Error as error:
            raise _raise_state_error("store initialization", error) from error

    @staticmethod
    def _verify_schema_version(connection: sqlite3.Connection) -> None:
        row = connection.execute("SELECT version FROM schema_metadata").fetchone()
        if row is None or int(row[0]) != SCHEMA_VERSION:
            recorded = "missing" if row is None else str(int(row[0]))
            raise StateError(f"unsupported operational store schema version: {recorded}")

    def transaction(self) -> AbstractContextManager[SQLiteOperationalUnitOfWork]:
        return _SqliteTransaction(self._open)

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, isolation_level=None)
        try:
            for pragma in PRAGMAS:
                connection.execute(pragma)
        except sqlite3.Error:
            connection.close()
            raise
        return connection

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        with closing(self._open()) as connection:
            yield connection


class _SqliteTransaction(AbstractContextManager[SQLiteOperationalUnitOfWork]):
    def __init__(self, open_connection: ConnectionOpener) -> None:
        self._open_connection = open_connection
        self._connection: sqlite3.Connection | None = None
        self._unit_of_work: SQLiteOperationalUnitOfWork | None = None

    def __enter__(self) -> SQLiteOperationalUnitOfWork:
        if self._connection is not None or self._unit_of_work is not None:
            raise StateError("transaction is already active")
        connection = self._open_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error:
            connection.close()
            raise
        self._connection = connection
        self._unit_of_work = SQLiteOperationalUnitOfWork(
            checkpoints=SQLiteCheckpointRepository(self._session),
            runs=SQLiteRunRepository(self._session),
            incidents=SQLiteIncidentRepository(self._session),
            outbox=SQLiteDeliveryOutboxRepository(self._session),
            connection=connection,
        )
        return self._unit_of_work

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        if self._connection is None:
            raise StateError("transaction is not active")
        yield self._connection

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        unit_of_work = self._unit_of_work
        connection = self._connection
        self._unit_of_work = None
        self._connection = None
        if unit_of_work is None or connection is None:
            return
        try:
            if not unit_of_work._finished:
                unit_of_work.rollback()
        except Exception as rollback_error:
            if exc_value is None:
                raise
            exc_value.add_note(f"operational store rollback also failed: {rollback_error}")
        finally:
            connection.close()


if TYPE_CHECKING:
    from mti_digest.application.incident_ports import (
        DeliveryOutboxRepository,
        IncidentRepository,
        OperationalStore,
        OperationalUnitOfWork,
        RunRepository,
        TransactionCheckpointRepository,
    )

    def _protocol_session() -> AbstractContextManager[sqlite3.Connection]:
        return nullcontext(cast("sqlite3.Connection", None))

    _store_protocol_check: OperationalStore = SQLiteOperationalStore(Path())
    _unit_of_work_protocol_check: OperationalUnitOfWork = SQLiteOperationalUnitOfWork(
        checkpoints=SQLiteCheckpointRepository(_protocol_session),
        runs=SQLiteRunRepository(_protocol_session),
        incidents=SQLiteIncidentRepository(_protocol_session),
        outbox=SQLiteDeliveryOutboxRepository(_protocol_session),
        connection=cast("sqlite3.Connection", None),
    )
    _checkpoint_repo_protocol_check: TransactionCheckpointRepository = SQLiteCheckpointRepository(
        _protocol_session
    )
    _run_repo_protocol_check: RunRepository = SQLiteRunRepository(_protocol_session)
    _incident_repo_protocol_check: IncidentRepository = SQLiteIncidentRepository(_protocol_session)
    _outbox_repo_protocol_check: DeliveryOutboxRepository = SQLiteDeliveryOutboxRepository(
        _protocol_session
    )


__all__ = [
    "SQLiteCheckpointRepository",
    "SQLiteDeliveryOutboxRepository",
    "SQLiteIncidentRepository",
    "SQLiteOperationalStore",
    "SQLiteOperationalUnitOfWork",
    "SQLiteRunRepository",
]
