"""Transactional SQLite operational store adapter."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import AbstractContextManager, closing, contextmanager, nullcontext
from dataclasses import asdict, fields, is_dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, cast

from mbi.adapters.state.sqlite_schema import (
    ATOMIC_ITEMS_STATEMENTS,
    PRAGMAS,
    SCHEMA_STATEMENTS,
    SCHEMA_VERSION,
)
from mbi.application.x_preprocess import (
    ClusterSeed,
    PreprocessDecision,
    extract_signal_entities,
)
from mbi.application.incident_ports import (
    STATUS_DEFAULT_LIMIT,
    STATUS_MAX_LIMIT,
    IncidentAuditReader,
    IncidentDetail,
    IncidentStatusEntry,
    ObservationExplanation,
    OutboxStatusCounts,
)
from mbi.domain.incidents import (
    DeliveryOutboxItem,
    Incident,
    IncidentDecision,
    IncidentRevision,
    Observation,
    ObservationFact,
    ObservationFeatures,
    RuleIncidentDecision,
)
from mbi.domain.models import Checkpoint, Message, RunManifest, RunTelemetry
from mbi.errors import CheckpointNotInitialized, StateError

_PENDING_STATUS = "pending"
_DELIVERED_STATUS = "delivered"
_FAILED_STATUS = "failed"
_RAW_MESSAGES_CREATE_SQL = """
    CREATE TABLE IF NOT EXISTS raw_messages(
        message_id INTEGER PRIMARY KEY,
        canonical_url TEXT,
        published_at TEXT,
        media_type TEXT,
        reply_to_id INTEGER,
        forwarded_from TEXT,
        raw_text TEXT NOT NULL,
        ingested_at TEXT NOT NULL
    )
"""
_AMBIGUOUS_STATUS = "ambiguous"
_UNASSIGNED_DECISION = "unassigned"
_DECISION_KINDS = frozenset(
    {
        "new_incident",
        "material_update",
        "duplicate_observation",
        "authoritative_confirmation",
        "uncertain",
        "unassigned",
        "excluded",
    }
)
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


def _json_ready(value: object) -> object:
    """Copy immutable domain containers into JSON-native values at the adapter boundary."""
    if isinstance(value, Mapping):
        return {key: _json_ready(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_ready(item) for item in value]
    if is_dataclass(value) and not isinstance(value, type):
        return {item.name: _json_ready(getattr(value, item.name)) for item in fields(value)}
    return value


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
            fact_id=fact.get("fact_id"),
            supersedes=fact.get("supersedes"),
            retracts=fact.get("retracts"),
        )
        for fact in raw
    )


def _check_decision_kind(kind: str, action: str) -> str:
    if kind not in _DECISION_KINDS:
        raise StateError(f"{action} uses unknown decision kind {kind!r}")
    return kind


def _decision_audit(decision: IncidentDecision | None) -> dict[str, object]:
    if decision is None:
        return {}
    _check_decision_kind(decision.kind, "observation decision")
    return {
        "decision_kind": decision.kind,
        "reason_codes": list(decision.reason_codes),
        "identity_confidence": decision.identity_confidence,
        "candidate_ids": list(decision.candidate_ids),
        "material_fact_types": sorted({fact.type for fact in decision.material_facts}),
    }


def clamp_audit_limit(limit: int) -> int:
    """Clamp a read-model limit to ``[1, STATUS_MAX_LIMIT]``."""
    if limit < 1:
        raise StateError("audit limit must be a positive integer")
    return min(limit, STATUS_MAX_LIMIT)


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
            raise CheckpointNotInitialized("no checkpoint recorded")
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


def _telemetry_from_payload(payload: Mapping[str, Any]) -> RunTelemetry:
    raw = payload.get("telemetry")
    if not isinstance(raw, Mapping):
        return RunTelemetry()

    def count(key: str) -> int:
        value = raw.get(key, 0)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    return RunTelemetry(
        codex_invocations=count("codex_invocations"),
        analysis_attempts=count("analysis_attempts"),
        prompt_bytes=count("prompt_bytes"),
        input_bytes=count("input_bytes"),
        rules_bytes=count("rules_bytes"),
        schema_bytes=count("schema_bytes"),
        bytes_out=count("bytes_out"),
        gatekeeper_evaluated=count("gatekeeper_evaluated"),
        gatekeeper_filtered=count("gatekeeper_filtered"),
        gatekeeper_hard_passed=count("gatekeeper_hard_passed"),
        duration_ms=count("duration_ms"),
    )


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
            telemetry=_telemetry_from_payload(payload),
        )


_JUNK_PUNCTUATION_RE = re.compile(r"^[:\s,;\[\]\{\}\(\)\"\'\\/]+$")
_JUNK_IDENTITY_WORDS = frozenset({
    "attacker", "attackers", "kẻ tấn công", "unknown", "invalid", "none", ":none", "null",
    "actors", "identifiers", "malware", "victim", "victims", ":[]}},", ":[", "[]", "{}",
    "chưa rõ", "chua ro", "n/a",
})
_GENERIC_MALWARE_TERMS = frozenset({
    "malware", "ransomware", "trojan", "infostealer", "stealer",
    "botnet", "phishing", "virus", "spyware", "backdoor", "rootkit",
    "worm", "c2", "c&c", "card skimmer", "card skimmers",
    "cryptocurrency clipper", "cryptocurrency clippers",
    "crypto clipper", "crypto clippers", "exploit kit", "exploit kits",
})
_UMBRELLA_VENDORS_SQL = frozenset({
    "microsoft", "google", "apple", "linux", "apache", "cisco",
    "oracle", "ibm", "adobe", "vmware", "red hat", "canonical",
    "debian", "ubuntu", "amazon", "amazon web services", "aws",
    "php", "f5", "nginx", "atlassian", "broadcom", "palo alto",
    "palo alto networks", "fortinet", "check point", "ivanti",
    "citrix", "cloudflare", "synology", "sap", "salesforce",
    "servicenow", "github", "gitlab", "mozilla", "samsung",
    "qualcomm", "intel", "amd", "nvidia", "docker", "kubernetes",
    "wordpress", "drupal", "joomla", "magento", "openssl", "python",
    "java", "node.js", "nodejs", "ruby", "rust", "go", "android",
    "ios", "windows", ".net", "asp.net", "meta", "anthropic", "openai",
})
_BROAD_SQL_IDENTITY_KEYS = frozenset({
    "ai model", "ai models", "ai agent", "ai agents", "cloud",
    "server", "web server", "database", "browser", "365",
    "office 365", "microsoft 365", "active directory", "aws customers",
})
_GENERIC_VICTIM_TERMS_SQL = frozenset({
    "organisation", "organisations", "organization", "organizations",
    "users", "user", "người dùng", "khách hàng", "customers",
    "developer", "developers", "lập trình viên", "nhà phát triển",
    "doanh nghiệp", "tổ chức", "các tổ chức", "enterprises", "companies",
    "ngân hàng", "các ngân hàng", "bank", "banks", "financial institutions",
    "tổ chức tài chính", "ngành tài chính", "ngành ngân hàng",
    "chính phủ", "cơ quan nhà nước", "government", "government agencies",
    "hạ tầng trọng yếu", "critical infrastructure",
    "người dùng android", "android users", "mobile banking users",
    "vietnam", "việt nam", "asia", "southeast asia", "đông nam á",
    "global organizations", "major global organizations",
})
_PLACEHOLDER_CVE_RE = re.compile(r"^CVE-(?:\d{4}|XXXX)-(?:X+|0{4,}|(\d)\1{4,})$", re.IGNORECASE)
_PURE_CVE_SQL_RE = re.compile(r"^CVE-\d{4}-\d+$", re.IGNORECASE)
_VENDOR_ADVISORY_SQL_RE = re.compile(
    r"^(?:GHSA-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}|PAN-SA-\d{4}-\d+|VMSA-\d{4}-\d+"
    r"|FG-IR-\d{2}-\d+|CISCO-SA-[A-Z0-9-]+|APSB\d{2}-\d+|SSSB-\d{4}-\d+|ZDI-\d{2}-\d+"
    r"|RUSTSEC-\d{4}-\d+|PYSEC-\d{4}-\d+|GO-\d{4}-\d+|DSA-\d{4}-\d+|USN-\d{4}-\d+"
    r"|RHSA-\d{4}:\d+|ICSA-\d{2}-\d+-\d+|VDE-\d{4}-\d+|CPU-[A-Z0-9-]+|MSRC-[A-Z0-9-]+"
    r"|ADV-\d{2,4}-[A-Z0-9-]+|SA-\d{4}-\d+|SEC-\d{4}-\d+|(?!CVE-)[A-Z]{2,8}-\d{2,4}-\d+)$",
    re.IGNORECASE,
)


def _is_broad_victim_sql(val: str) -> bool:
    low = " ".join(val.strip().split()).lower()
    if not low or len(low) < 3 or low.isdigit():
        return True
    return low in _JUNK_IDENTITY_WORDS or low in _GENERIC_VICTIM_TERMS_SQL or low in _BROAD_SQL_IDENTITY_KEYS


def _is_non_cve_advisory_sql(val: str) -> bool:
    cleaned = val.strip()
    if not cleaned or _PURE_CVE_SQL_RE.match(cleaned) or _PLACEHOLDER_CVE_RE.match(cleaned):
        return False
    return _VENDOR_ADVISORY_SQL_RE.match(cleaned) is not None


def _is_broad_sql_key(val: str) -> bool:
    low = " ".join(val.strip().split()).lower()
    if not low or len(low) < 3 or low.isdigit():
        return True
    if low in _JUNK_IDENTITY_WORDS or low in _GENERIC_MALWARE_TERMS or low in _UMBRELLA_VENDORS_SQL or low in _BROAD_SQL_IDENTITY_KEYS:
        return True
    if _PLACEHOLDER_CVE_RE.match(val.strip()):
        return True
    if ";" in low:
        v, p = (part.strip() for part in low.split(";", 1))
        if v in _UMBRELLA_VENDORS_SQL and (not p or p == v or p in _JUNK_IDENTITY_WORDS):
            return True
    return False


def _sanitize_identity_value(val: str) -> list[str]:
    if not val or not isinstance(val, str):
        return []
    # Preserve "Vendor; Product" pairs intact instead of splitting bare umbrella vendors into standalone keys.
    # Split comma-separated and pipe-separated composite strings (e.g. "CVE-2026-1, CVE-2026-2", "Roundcube|ImageMagick").
    parts = re.split(r'[,|]\s*', val) if (',' in val or '|' in val) else [val]
    results: list[str] = []
    for part in parts:
        clean = re.sub(r'^[:\s\[\]\{\}"]+|[:\s\[\]\{\}"]+$', '', part).strip()
        if not clean or len(clean) < 2:
            continue
        if _JUNK_PUNCTUATION_RE.match(part) or _JUNK_PUNCTUATION_RE.match(clean):
            continue
        if clean.lower() in _JUNK_IDENTITY_WORDS or _is_broad_sql_key(clean):
            continue
        if any(ch in clean for ch in ('{', '}', '[', ']')):
            continue
        if clean not in results:
            results.append(clean)
    return results


def _safe_insert_identities(
    connection: sqlite3.Connection,
    incident_id: str,
    identity_keys: Iterable[str],
    rule_id: str,
    first_seen: str,
    last_seen: str,
) -> None:
    try:
        clean_keys: list[str] = []
        for raw_key in identity_keys:
            clean_keys.extend(_sanitize_identity_value(raw_key))
        for key in dict.fromkeys(clean_keys):
            connection.execute(
                """
                INSERT OR REPLACE INTO incident_identities
                (incident_id, identity_key, rule_id, first_seen_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (incident_id, key, rule_id, first_seen, last_seen),
            )
    except sqlite3.OperationalError:
        pass


def _safe_delete_identities(
    connection: sqlite3.Connection,
    incident_id: str,
    rule_id: str = "",
) -> None:
    try:
        connection.execute(
            "DELETE FROM incident_identities WHERE incident_id = ? AND rule_id = ?",
            (incident_id, rule_id),
        )
    except sqlite3.OperationalError:
        pass


def _safe_index_semantic(
    connection: sqlite3.Connection,
    incident_id: str,
    text: str,
) -> None:
    if not text.strip():
        return
    try:
        from mbi.adapters.analysis.semantic_matcher import TFIDFVectorEncoder
        vector = TFIDFVectorEncoder().encode(text)
        now_iso = _utc_now()
        connection.execute(
            """
            INSERT INTO incident_semantic_vectors(incident_id, text_content, vector_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(incident_id) DO UPDATE SET
              text_content = excluded.text_content,
              vector_json = excluded.vector_json,
              updated_at = excluded.updated_at
            """,
            (incident_id, text, json.dumps(vector), now_iso),
        )
    except (sqlite3.OperationalError, ImportError):
        pass


class SQLiteIncidentRepository:
    def __init__(self, session: ConnectionSession) -> None:
        self._session = session

    def create(self, incident: Incident) -> None:
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    INSERT INTO incidents(
                        incident_id, first_seen_at,
                        last_seen_at, identity_json, current_facts_json
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        incident.incident_id,
                        _timestamp(incident.first_seen_at),
                        _timestamp(incident.last_seen_at),
                        _json_encode(list(incident.identity_keys), "incident identity"),
                        _facts_to_json(incident.current_facts, "incident fact"),
                    ),
                )
                _safe_insert_identities(
                    connection,
                    incident.incident_id,
                    incident.identity_keys,
                    rule_id="",
                    first_seen=_timestamp(incident.first_seen_at),
                    last_seen=_timestamp(incident.last_seen_at),
                )
                _safe_index_semantic(
                    connection,
                    incident.incident_id,
                    " ".join([*incident.identity_keys, *(f.value for f in incident.current_facts)]),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("incident write", error) from error

    def update(self, incident: Incident) -> None:
        try:
            with self._session() as connection:
                cursor = connection.execute(
                    """UPDATE incidents SET first_seen_at=?, last_seen_at=?, identity_json=?, current_facts_json=?
                       WHERE incident_id=?""",
                    (_timestamp(incident.first_seen_at), _timestamp(incident.last_seen_at),
                     _json_encode(list(incident.identity_keys), "incident identity"),
                     _facts_to_json(incident.current_facts, "incident fact"), incident.incident_id),
                )
                if cursor.rowcount != 1:
                    raise StateError(f"unknown incident {incident.incident_id!r}")
                _safe_delete_identities(connection, incident.incident_id, rule_id="")
                _safe_insert_identities(
                    connection,
                    incident.incident_id,
                    incident.identity_keys,
                    rule_id="",
                    first_seen=_timestamp(incident.first_seen_at),
                    last_seen=_timestamp(incident.last_seen_at),
                )
                _safe_index_semantic(
                    connection,
                    incident.incident_id,
                    " ".join([*incident.identity_keys, *(f.value for f in incident.current_facts)]),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("incident update", error) from error

    def upsert_rule_state(
        self, incident_id: str, rule_id: str, first_seen_at: datetime, last_seen_at: datetime,
        identity: Mapping[str, str] | None = None,
    ) -> None:
        try:
            sanitized_identity: dict[str, str] = {}
            if identity:
                for k, v in identity.items():
                    clean_k = re.sub(r'[^a-zA-Z0-9_\-]', '', str(k)).strip()
                    clean_v = str(v).strip()
                    if (
                        clean_k
                        and clean_v
                        and len(clean_v) >= 2
                        and not _JUNK_PUNCTUATION_RE.match(clean_v)
                        and clean_v.lower() not in _JUNK_IDENTITY_WORDS
                        and not any(clean_v.startswith(pfx) for pfx in (":", "[", "{", ",", "/"))
                    ):
                        sanitized_identity[clean_k] = clean_v
            with self._session() as connection:
                existing_row = connection.execute(
                    "SELECT identity_json FROM incident_rule_state WHERE incident_id = ? AND rule_id = ?",
                    (incident_id, rule_id),
                ).fetchone()
                merged_identity: dict[str, str] = {}
                if existing_row and existing_row[0]:
                    try:
                        parsed_existing = json.loads(existing_row[0])
                        if isinstance(parsed_existing, dict):
                            for ek, ev in parsed_existing.items():
                                if isinstance(ek, str) and isinstance(ev, str) and ev.strip():
                                    merged_identity[ek] = ev.strip()
                    except (ValueError, TypeError):
                        pass
                for k, v in sanitized_identity.items():
                    existing_val = merged_identity.get(k, "").strip()
                    is_existing_specific = (
                        bool(existing_val)
                        and existing_val.lower() not in _JUNK_IDENTITY_WORDS
                        and (k != "malware" or existing_val.lower() not in _GENERIC_MALWARE_TERMS)
                    )
                    is_new_generic_or_junk = (
                        v.lower() in _JUNK_IDENTITY_WORDS
                        or (k == "malware" and v.lower() in _GENERIC_MALWARE_TERMS)
                    )
                    if is_existing_specific and is_new_generic_or_junk:
                        continue
                    merged_identity[k] = v
                connection.execute(
                    """INSERT INTO incident_rule_state
                       (incident_id, rule_id, first_seen_at, last_seen_at, identity_json)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(incident_id, rule_id) DO UPDATE SET
                       first_seen_at=MIN(first_seen_at, excluded.first_seen_at),
                       last_seen_at=MAX(last_seen_at, excluded.last_seen_at),
                       identity_json=CASE WHEN excluded.identity_json != '{}' THEN excluded.identity_json ELSE identity_json END""",
                    (incident_id, rule_id, _timestamp(first_seen_at), _timestamp(last_seen_at),
                     _json_encode(merged_identity, "rule identity")),
                )
                if merged_identity:
                    _safe_insert_identities(
                        connection,
                        incident_id,
                        merged_identity.values(),
                        rule_id=rule_id,
                        first_seen=_timestamp(first_seen_at),
                        last_seen=_timestamp(last_seen_at),
                    )
        except sqlite3.Error as error:
            raise _raise_state_error("rule state write", error) from error

    def save_policy_snapshot(self, policy_hash: str, payload_json: str) -> None:
        try:
            with self._session() as connection:
                connection.execute(
                    "INSERT OR IGNORE INTO rule_policy_snapshots(policy_hash, payload_json) VALUES (?, ?)",
                    (policy_hash, payload_json),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("policy snapshot write", error) from error

    def add_rule_decision(self, decision: RuleIncidentDecision, message_id: int) -> None:
        try:
            with self._session() as connection:
                connection.execute(
                    """INSERT INTO observation_rule_decisions
                       (message_id, rule_id, incident_id, policy_hash, decision_kind, reason_codes_json)
                       VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(message_id, rule_id) DO UPDATE SET
                       incident_id=excluded.incident_id, policy_hash=excluded.policy_hash,
                       decision_kind=excluded.decision_kind, reason_codes_json=excluded.reason_codes_json""",
                    (message_id, decision.rule_id, decision.incident_id, decision.policy_hash,
                     decision.kind, _json_encode(list(decision.reason_codes), "rule decision")),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("rule decision write", error) from error

    def get(self, incident_id: str) -> Incident | None:
        try:
            with self._session() as connection:
                row = connection.execute(
                    """
                    SELECT incident_id, first_seen_at,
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

    def candidates(
        self, features: ObservationFeatures, as_of: datetime, rule_id: str | None = None,
        *,
        identity_fields: tuple[str, ...] = (),
        identity_key_groups: tuple[tuple[str, ...], ...] = (),
    ) -> tuple[Incident, ...]:
        """Return deterministic candidate incidents for an observation.

        Identity matching is pushed into SQL via JSON1 over ``identity_json`` so
        no matching incident can be silently dropped by the result cap; the
        cap is applied only after matching. Ordering is
        ``last_seen_at DESC, incident_id ASC`` for determinism. Final matching
        semantics are owned by the Task 6 candidate-matching slice.
        """
        as_of_iso = _timestamp(as_of) if as_of.tzinfo is not None else _timestamp(as_of.replace(tzinfo=UTC))
        effective_fields = tuple(dict.fromkeys((
            *identity_fields,
            *(field for group in identity_key_groups for field in group),
        )))
        cross_field_raw: list[str] = []
        for raw_val in features.identifiers:
            cleaned = raw_val.strip()
            upper = cleaned.upper()
            if _PLACEHOLDER_CVE_RE.match(upper):
                continue
            if re.match(
                r"^(?:CVE-\d{4}-\d+|GHSA-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}"
                r"|PAN-SA-\d{4}-\d+|VMSA-\d{4}-\d+|FG-IR-\d{2}-\d+|CISCO-SA-[A-Z0-9-]+"
                r"|APSB\d{2}-\d+|SSSB-\d{4}-\d+|ZDI-\d{2}-\d+|RUSTSEC-\d{4}-\d+"
                r"|PYSEC-\d{4}-\d+|GO-\d{4}-\d+|DSA-\d{4}-\d+|USN-\d{4}-\d+"
                r"|RHSA-\d{4}:\d+|ICSA-\d{2}-\d+-\d+|VDE-\d{4}-\d+)$",
                upper,
            ):
                cross_field_raw.append(upper)
            elif (
                "." not in cleaned
                and ":" not in cleaned
                and len(cleaned) >= 4
                and not _is_broad_sql_key(cleaned)
            ):
                cross_field_raw.append(upper)
        for raw_malware in features.malware:
            cleaned = raw_malware.strip()
            lower = cleaned.lower()
            if (
                len(cleaned) >= 4
                and lower not in _JUNK_IDENTITY_WORDS
                and lower not in _GENERIC_MALWARE_TERMS
            ):
                cross_field_raw.append(cleaned.upper())
        if "victims" in effective_fields:
            for raw_victim in features.victims:
                cleaned = raw_victim.strip()
                if not _is_broad_victim_sql(cleaned) and not _is_broad_sql_key(cleaned):
                    cross_field_raw.append(cleaned.upper())
        if "actors" in effective_fields:
            for raw_actor in features.actors:
                cleaned = raw_actor.strip()
                if len(cleaned) >= 3 and cleaned.lower() not in _JUNK_IDENTITY_WORDS and not _is_broad_sql_key(cleaned):
                    cross_field_raw.append(cleaned.upper())
        cross_field_keys = list(dict.fromkeys(cross_field_raw))

        if rule_id:
            mapped = dict(features.identity_by_rule.get(rule_id, {}))
            for field in effective_fields:
                if not str(mapped.get(field, "")).strip():
                    if field == "identifiers" and features.identifiers and str(features.identifiers[0]).strip():
                        mapped[field] = str(features.identifiers[0]).strip()
                    elif field == "advisory_id" and features.identifiers:
                        adv = next((i.strip() for i in features.identifiers if _is_non_cve_advisory_sql(i)), None)
                        if adv:
                            mapped[field] = adv
                    elif field == "malware" and features.malware and str(features.malware[0]).strip():
                        mapped[field] = str(features.malware[0]).strip()
                    elif field == "actors" and features.actors and str(features.actors[0]).strip():
                        mapped[field] = str(features.actors[0]).strip()
                    elif field == "victims" and features.victims:
                        concrete = next((v.strip() for v in features.victims if not _is_broad_victim_sql(v)), None)
                        if concrete:
                            mapped[field] = concrete
                    elif field == "vendors_products" and features.vendors_products and str(features.vendors_products[0]).strip():
                        mapped[field] = str(features.vendors_products[0]).strip()
                    elif field == "vendor" and features.vendors_products and str(features.vendors_products[0]).strip():
                        raw_vp = str(features.vendors_products[0]).strip()
                        vendor_name = raw_vp.split(";", 1)[0].strip() if ";" in raw_vp else raw_vp
                        if vendor_name:
                            mapped[field] = vendor_name

            mapped_identity: dict[str, str] = {}
            for field in effective_fields:
                if field not in mapped:
                    continue
                val_str = str(mapped[field]).strip()
                val_lower = val_str.lower()
                if (
                    not val_str
                    or _JUNK_PUNCTUATION_RE.match(val_str)
                    or val_lower in _JUNK_IDENTITY_WORDS
                ):
                    continue
                if field == "malware" and val_lower in _GENERIC_MALWARE_TERMS:
                    continue
                if field == "victims" and _is_broad_victim_sql(val_str):
                    continue
                if identity_key_groups and field == "advisory_id" and _PURE_CVE_SQL_RE.match(val_str):
                    continue
                mapped_identity[field] = val_str

            if not mapped_identity and not cross_field_keys:
                return ()

            rule_params: list[str] = []

            def _build_field_clause(k: str, v: str) -> str:
                if k == "vendors_products" and ";" in v and len(v.split(";", 1)[0].strip()) >= 4:
                    vendor_prefix = v.split(";", 1)[0].strip()
                    if vendor_prefix.lower() not in _UMBRELLA_VENDORS_SQL:
                        rule_params.extend((k, v, v, v, v, vendor_prefix))
                        return (
                            "EXISTS ("
                            "SELECT 1 FROM json_each(rule_state.identity_json) AS identity_pair "
                            "WHERE identity_pair.key = ? "
                            "AND ("
                            "identity_pair.value = ? "
                            "OR (length(?) >= 4 AND (identity_pair.value LIKE '%' || ? || '%' OR ? LIKE '%' || identity_pair.value || '%')) "
                            "OR lower(identity_pair.value) LIKE lower(?) || ';%'"
                            ")"
                            ")"
                        )
                if k == "identifiers" and "vendors_products" in mapped_identity and not identity_key_groups:
                    rule_params.extend((k, v, v, v, v, as_of_iso))
                    return (
                        "("
                        "EXISTS ("
                        "SELECT 1 FROM json_each(rule_state.identity_json) AS identity_pair "
                        "WHERE identity_pair.key = ? "
                        "AND (identity_pair.value = ? OR (length(?) >= 4 AND (identity_pair.value LIKE '%' || ? || '%' OR ? LIKE '%' || identity_pair.value || '%')))"
                        ") "
                        "OR ("
                        "(json_extract(rule_state.identity_json, '$.identifiers') IS NULL "
                        "OR lower(json_extract(rule_state.identity_json, '$.identifiers')) IN ('chưa rõ', 'chua ro', 'unknown', 'none', 'n/a')) "
                        "AND ABS(julianday(?) - julianday(COALESCE(rule_state.last_seen_at, incidents.last_seen_at))) <= 3.0"
                        ")"
                        ")"
                    )
                rule_params.extend((k, v, v, v, v))
                return (
                    "EXISTS ("
                    "SELECT 1 FROM json_each(rule_state.identity_json) AS identity_pair "
                    "WHERE identity_pair.key = ? "
                    "AND (identity_pair.value = ? OR (length(?) >= 4 AND (identity_pair.value LIKE '%' || ? || '%' OR ? LIKE '%' || identity_pair.value || '%')))"
                    ")"
                )

            if identity_key_groups:
                group_clauses: list[str] = []
                for grp in identity_key_groups:
                    if all(field in mapped_identity for field in grp):
                        parts = [_build_field_clause(field, mapped_identity[field]) for field in grp]
                        group_clauses.append(f"({' AND '.join(parts)})")
                rule_match = " OR ".join(group_clauses) if group_clauses else "0 = 1"
            else:
                match_clauses = [_build_field_clause(k, v) for k, v in mapped_identity.items()]
                rule_match = " AND ".join(match_clauses) if match_clauses else "0 = 1"

            if cross_field_keys:
                cve_placeholders = ",".join("?" for _ in cross_field_keys)
                cve_match = f"incidents.incident_id IN (SELECT incident_id FROM incident_identities WHERE UPPER(identity_key) IN ({cve_placeholders}))"  # nosec B608
                where_match = f"(({rule_match}) AND rule_state.incident_id IS NOT NULL) OR ({cve_match})"
                identity_params = [*rule_params, *cross_field_keys]
            else:
                where_match = f"({rule_match}) AND rule_state.incident_id IS NOT NULL"
                identity_params = rule_params
        else:
            identity_keys = list(dict.fromkeys((*features.identifiers, *features.actors, *features.malware, *features.vendors_products)))
            if identity_keys:
                placeholders = ",".join("?" for _ in identity_keys)
                where_match = f"incidents.incident_id IN (SELECT incident_id FROM incident_identities WHERE identity_key IN ({placeholders}))"  # nosec B608
                identity_params = identity_keys
            else:
                where_match = "0 = 1"
                identity_params = []
        try:
            with self._session() as connection:
                query_sql = f"""
                    SELECT incidents.incident_id,
                           COALESCE(rule_state.first_seen_at, incidents.first_seen_at),
                           COALESCE(rule_state.last_seen_at, incidents.last_seen_at),
                           incidents.identity_json, incidents.current_facts_json
                    FROM incidents
                    LEFT JOIN incident_rule_state AS rule_state
                      ON rule_state.incident_id = incidents.incident_id
                     AND rule_state.rule_id = ?
                    WHERE ({where_match})
                    ORDER BY 3 DESC, 1 ASC
                    LIMIT ?
                    """  # nosec B608
                rows = connection.execute(
                    query_sql,
                    (rule_id, *identity_params, _CANDIDATE_LIMIT),
                ).fetchall()
        except sqlite3.OperationalError as op_err:
            if "incident_identities" in str(op_err):
                if rule_id and cross_field_keys:
                    cve_clauses = [
                        "EXISTS (SELECT 1 FROM json_each(incidents.identity_json) WHERE UPPER(json_each.value) = ?)"
                        for _ in cross_field_keys
                    ]
                    cve_match = " OR ".join(cve_clauses)
                    fallback_where = f"(({rule_match}) AND rule_state.incident_id IS NOT NULL) OR ({cve_match})"
                    fallback_params = [*rule_params, *cross_field_keys]
                else:
                    fallback_clauses = [
                        "EXISTS (SELECT 1 FROM json_each(incidents.identity_json) WHERE UPPER(json_each.value) = ?)"
                        if rule_id
                        else "EXISTS (SELECT 1 FROM json_each(incidents.identity_json) WHERE json_each.value = ?)"
                        for _ in (identity_keys if not rule_id else cross_field_keys)
                    ]
                    fallback_match = " OR ".join(fallback_clauses) if fallback_clauses else "0 = 1"
                    fallback_where = fallback_match
                    fallback_params = (identity_keys if not rule_id else cross_field_keys)
                with self._session() as connection:
                    fallback_sql = f"""
                        SELECT incidents.incident_id,
                               COALESCE(rule_state.first_seen_at, incidents.first_seen_at),
                               COALESCE(rule_state.last_seen_at, incidents.last_seen_at),
                               incidents.identity_json, incidents.current_facts_json
                        FROM incidents
                        LEFT JOIN incident_rule_state AS rule_state
                          ON rule_state.incident_id = incidents.incident_id
                         AND rule_state.rule_id = ?
                        WHERE ({fallback_where})
                        ORDER BY 3 DESC, 1 ASC
                        LIMIT ?
                        """  # nosec B608
                    rows = connection.execute(
                        fallback_sql,
                        (rule_id, *fallback_params, _CANDIDATE_LIMIT),
                    ).fetchall()
            else:
                raise _raise_state_error("incident candidate read", op_err) from op_err
        except sqlite3.Error as error:
            raise _raise_state_error("incident candidate read", error) from error

        if not rows and not rule_id:
            query_text = " ".join([
                *features.identifiers,
                *features.actors,
                *features.malware,
                *features.vendors_products,
                *(f.value for f in features.facts),
            ]).strip()
            if query_text:
                try:
                    from mbi.adapters.analysis.semantic_matcher import (
                        TFIDFVectorEncoder,
                        cosine_similarity,
                    )
                    encoder = TFIDFVectorEncoder()
                    query_vec = encoder.encode(query_text)
                    with self._session() as connection:
                        vec_rows = connection.execute(
                            "SELECT incident_id, vector_json FROM incident_semantic_vectors"
                        ).fetchall()
                        matched_ids = []
                        for inc_id, vec_json in vec_rows:
                            try:
                                vec = json.loads(vec_json)
                                if cosine_similarity(query_vec, vec) >= 0.80:
                                    matched_ids.append(inc_id)
                            except Exception:
                                continue
                        if matched_ids:
                            placeholders = ",".join("?" for _ in matched_ids[:_CANDIDATE_LIMIT])
                            matched_sql = f"""
                                SELECT incidents.incident_id,
                                       COALESCE(rule_state.first_seen_at, incidents.first_seen_at),
                                       COALESCE(rule_state.last_seen_at, incidents.last_seen_at),
                                       incidents.identity_json, incidents.current_facts_json
                                FROM incidents
                                LEFT JOIN incident_rule_state AS rule_state
                                  ON rule_state.incident_id = incidents.incident_id
                                 AND rule_state.rule_id = ?
                                WHERE incidents.incident_id IN ({placeholders})
                                AND (? IS NULL OR rule_state.incident_id IS NOT NULL)
                                ORDER BY 3 DESC, 1 ASC
                                LIMIT ?
                                """  # nosec B608
                            rows = connection.execute(
                                matched_sql,
                                (rule_id, *matched_ids[:_CANDIDATE_LIMIT], rule_id, _CANDIDATE_LIMIT),
                            ).fetchall()
                except Exception:
                    pass

        return tuple(_incident_from_row(row) for row in rows)

    def active_context_digest(self, *, limit: int = 40, lookback_days: int = 14) -> str:
        """Build a compact canonical summary of recent active incidents for LLM context."""
        try:
            with self._session() as connection:
                rows = connection.execute(
                    """
                    SELECT incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json
                    FROM incidents
                    ORDER BY last_seen_at DESC, incident_id ASC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
                if not rows:
                    return ""
                newest_dt = _parse_timestamp(rows[0][2])
                cutoff = newest_dt - timedelta(days=lookback_days)
                recent_rows = [row for row in rows if _parse_timestamp(row[2]) >= cutoff]
                if not recent_rows:
                    return ""
                # Sort append-only by (first_seen_at, incident_id) so existing prefix lines stay
                # byte-identical across runs for LLM KV-cache reuse.
                recent_rows.sort(key=lambda row: (str(row[1]), str(row[0])))
                incident_ids = [row[0] for row in recent_rows]
                placeholders = ",".join("?" for _ in incident_ids)
                rule_rows = connection.execute(
                    f"""
                    SELECT incident_id, rule_id
                    FROM incident_rule_state
                    WHERE incident_id IN ({placeholders})
                    ORDER BY rule_id ASC
                    """,  # nosec B608
                    incident_ids,
                ).fetchall()
        except sqlite3.Error:
            return ""

        rules_by_inc: dict[str, list[str]] = {}
        for inc_id, r_id in rule_rows:
            rules_by_inc.setdefault(inc_id, []).append(r_id)

        lines: list[str] = []
        for inc_id, _first_seen_at, last_seen_at, identity_json, facts_json in recent_rows:
            rules_str = ", ".join(rules_by_inc.get(inc_id, ())) or "none"
            fact_values: list[str] = []
            try:
                raw_facts = json.loads(facts_json)
                if isinstance(raw_facts, list):
                    for fact in raw_facts:
                        if isinstance(fact, dict):
                            val = str(fact.get("value", "")).strip()
                            if val:
                                fact_values.append(val)
                                if len(fact_values) >= 3:
                                    break
            except (ValueError, TypeError):
                pass
            facts_str = "; ".join(fact_values)[:240]
            last_seen_day = str(last_seen_at)[:10]
            lines.append(
                f"- [{inc_id}] (last_seen: {last_seen_day} | rules: {rules_str}) | identities: {identity_json} | facts: {facts_str}"
            )
        return (
            "Các hồ sơ sự việc đang theo dõi gần đây (Active Incident Knowledge Base - nếu tin nhắn mới cùng thuộc một sự việc/chiến dịch dưới đây, BẮT BUỘC tái sử dụng đúng chuỗi định danh canonical trong identities cho vendors_products, malware, identifiers):\n"
            + "\n".join(lines)
        )

    def add_source(self, incident_id: str, observation: Observation) -> None:
        try:
            with self._session() as connection:
                connection.execute(
                    """INSERT OR REPLACE INTO incident_sources
                       (incident_id, message_id, canonical_url, source_role)
                       VALUES (?, ?, ?, ?)""",
                    (incident_id, observation.message_id, observation.canonical_url,
                     observation.features.source_role),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("incident source write", error) from error

    def add_revision(self, revision: IncidentRevision) -> None:
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO incident_revisions(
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

    def add_observation(
        self,
        incident_id: str | None,
        observation: Observation,
        *,
        decision: IncidentDecision | None = None,
    ) -> None:
        audit: dict[str, object] = {
            "canonical_url": observation.canonical_url,
            "content_hash": observation.content_hash,
            "ingested_at": _utc_now(),
            "published_at": _timestamp(observation.published_at) if observation.published_at else None,
            "identity_shadow": dict(observation.identity_shadow),
        }
        if observation.canonical_summary:
            audit["canonical_summary"] = observation.canonical_summary
        audit.update(_decision_audit(decision))
        decision_kind = decision.kind if decision is not None else _UNASSIGNED_DECISION
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    INSERT INTO observations(
                        message_id, incident_id, features_json, decision, audit_json
                    )
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(message_id) DO UPDATE SET
                      incident_id=excluded.incident_id, features_json=excluded.features_json,
                      decision=excluded.decision, audit_json=excluded.audit_json
                    """,
                    (
                        observation.message_id,
                        incident_id,
                        _json_encode(_json_ready(observation.features), "observation feature"),
                        _check_decision_kind(decision_kind, "observation write"),
                        _json_encode(audit, "observation audit"),
                    ),
                )
                if incident_id is not None:
                    connection.execute(
                        """
                        INSERT OR REPLACE INTO incident_sources(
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

    def save_raw_message(self, message: Message) -> None:
        """Persist raw source text and provenance idempotently by message_id."""
        sql = """
            INSERT INTO raw_messages(
                message_id, canonical_url, published_at, media_type,
                reply_to_id, forwarded_from, raw_text, ingested_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(message_id) DO UPDATE SET
              canonical_url = COALESCE(excluded.canonical_url, raw_messages.canonical_url),
              published_at = COALESCE(excluded.published_at, raw_messages.published_at),
              media_type = COALESCE(excluded.media_type, raw_messages.media_type),
              reply_to_id = COALESCE(excluded.reply_to_id, raw_messages.reply_to_id),
              forwarded_from = COALESCE(excluded.forwarded_from, raw_messages.forwarded_from),
              raw_text = excluded.raw_text,
              ingested_at = excluded.ingested_at
        """
        params = (
            message.id,
            message.url,
            _timestamp(message.timestamp),
            message.media_type,
            message.reply_to_id,
            message.forwarded_from,
            message.text,
            _utc_now(),
        )
        try:
            with self._session() as connection:
                try:
                    connection.execute(sql, params)
                except sqlite3.OperationalError as error:
                    if "no such table" not in str(error).lower():
                        raise
                    connection.execute(_RAW_MESSAGES_CREATE_SQL)
                    connection.execute(sql, params)
        except sqlite3.Error as error:
            raise _raise_state_error("raw message write", error) from error

    def record_observation_decision(self, message_id: int, decision: IncidentDecision) -> None:
        """Backfill or correct the stored decision for one observation.

        Merges the decision payload into the existing audit document so the
        original provenance (canonical URL, content hash) is preserved.
        """
        payload = _decision_audit(decision)
        try:
            with self._session() as connection:
                row = connection.execute(
                    "SELECT audit_json FROM observations WHERE message_id = ?",
                    (message_id,),
                ).fetchone()
                if row is None:
                    raise StateError(f"unknown observation {message_id!r}")
                try:
                    audit = json.loads(row[0])
                except json.JSONDecodeError as error:
                    raise StateError(f"observation {message_id!r} has corrupt audit") from error
                if not isinstance(audit, dict):
                    raise StateError(f"observation {message_id!r} has corrupt audit")
                audit.update(payload)
                cursor = connection.execute(
                    "UPDATE observations SET decision = ?, audit_json = ? WHERE message_id = ?",
                    (
                        decision.kind,
                        _json_encode(audit, "observation audit"),
                        message_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StateError(f"unknown observation {message_id!r}")
        except sqlite3.Error as error:
            raise _raise_state_error("observation decision write", error) from error

    def save_atomic_item(
        self, decision: PreprocessDecision, *, teacher_model_id: str = ""
    ) -> None:
        """Persist one preprocessed atomic item and its routing/cluster metadata."""
        item = decision.item
        sql = """
            INSERT INTO atomic_items(
                item_key, source_uid, source_profile, synthetic_obs_id,
                parent_msg_id, item_index, published_at, telegram_url, x_url,
                x_handle, tweet_id, raw_text, clean_text, dedup_text,
                content_sha256, parent_tags_json, extracted_cves_json,
                extracted_advisories_json, split_mode, source_tier, action,
                action_reason, dedup_cluster_id, cluster_rep_item_key,
                similarity_score, preprocess_version, teacher_model_id,
                label_tier, ingested_at
            )
            VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT(item_key) DO UPDATE SET
                source_uid = excluded.source_uid,
                synthetic_obs_id = excluded.synthetic_obs_id,
                telegram_url = COALESCE(excluded.telegram_url, atomic_items.telegram_url),
                x_url = COALESCE(excluded.x_url, atomic_items.x_url),
                raw_text = excluded.raw_text,
                clean_text = excluded.clean_text,
                dedup_text = excluded.dedup_text,
                content_sha256 = excluded.content_sha256,
                parent_tags_json = excluded.parent_tags_json,
                extracted_cves_json = excluded.extracted_cves_json,
                extracted_advisories_json = excluded.extracted_advisories_json,
                split_mode = excluded.split_mode,
                source_tier = excluded.source_tier,
                action = excluded.action,
                action_reason = excluded.action_reason,
                dedup_cluster_id = excluded.dedup_cluster_id,
                cluster_rep_item_key = excluded.cluster_rep_item_key,
                similarity_score = excluded.similarity_score,
                preprocess_version = excluded.preprocess_version,
                teacher_model_id = CASE
                    WHEN excluded.teacher_model_id != '' THEN excluded.teacher_model_id
                    ELSE atomic_items.teacher_model_id
                END,
                label_tier = excluded.label_tier,
                ingested_at = excluded.ingested_at
        """
        params = (
            item.item_key,
            item.source_uid,
            item.source_profile,
            item.synthetic_obs_id,
            item.parent_msg_id,
            item.item_index,
            _timestamp(item.published_at),
            item.telegram_url,
            item.x_url,
            item.x_handle,
            item.tweet_id,
            item.raw_text,
            item.clean_text,
            item.dedup_text,
            item.content_sha256,
            _json_encode(list(item.parent_tags), "atomic item parent tags"),
            _json_encode(list(item.extracted_cves), "atomic item cves"),
            _json_encode(list(item.extracted_advisories), "atomic item advisories"),
            item.split_mode,
            item.source_tier,
            decision.action,
            decision.reason,
            decision.dedup_cluster_id,
            decision.cluster_rep_item_key,
            float(decision.similarity_score),
            item.preprocess_version,
            teacher_model_id,
            decision.label_tier,
            _utc_now(),
        )
        try:
            with self._session() as connection:
                try:
                    connection.execute(sql, params)
                except sqlite3.OperationalError as error:
                    if "no such table" not in str(error).lower():
                        raise
                    for statement in ATOMIC_ITEMS_STATEMENTS:
                        connection.execute(statement)
                    connection.execute(sql, params)
        except sqlite3.Error as error:
            raise _raise_state_error("atomic item write", error) from error

    def load_recent_cluster_seeds(
        self, *, hours: int = 48, limit: int = 2000
    ) -> tuple[ClusterSeed, ...]:
        """Load cluster representatives and merged signals from the recent dedup window."""
        cutoff = _timestamp(datetime.now(UTC) - timedelta(hours=max(1, hours)))
        sql = """
            SELECT
                item_key,
                dedup_cluster_id,
                dedup_text,
                clean_text,
                tweet_id,
                content_sha256,
                extracted_cves_json,
                cluster_rep_item_key
            FROM atomic_items
            WHERE published_at >= ?
            ORDER BY published_at ASC, synthetic_obs_id ASC
            LIMIT ?
        """
        try:
            with self._session() as connection:
                try:
                    rows = connection.execute(sql, (cutoff, max(1, limit))).fetchall()
                except sqlite3.OperationalError as error:
                    if "no such table" in str(error).lower():
                        return ()
                    raise
        except sqlite3.Error as error:
            raise _raise_state_error("atomic cluster seed read", error) from error

        clusters: dict[str, dict[str, Any]] = {}
        for (
            item_key,
            cluster_id,
            dedup_text,
            clean_text,
            tweet_id,
            content_sha256,
            cves_json,
            rep_key,
        ) in rows:
            try:
                parsed_cves = [str(c).upper() for c in json.loads(cves_json or "[]")]
            except (TypeError, json.JSONDecodeError):
                parsed_cves = []
            signals = extract_signal_entities(str(clean_text or ""))
            entry = clusters.get(cluster_id)
            if entry is None:
                entry = {
                    "item_key": str(item_key),
                    "dedup_cluster_id": str(cluster_id),
                    "dedup_text": str(dedup_text or ""),
                    "tweet_id": str(tweet_id or ""),
                    "content_sha256": str(content_sha256 or ""),
                    "cves": set(parsed_cves),
                    "signals": set(signals),
                }
                clusters[cluster_id] = entry
            else:
                if str(item_key) == str(rep_key):
                    entry["item_key"] = str(item_key)
                    entry["dedup_text"] = str(dedup_text or "")
                    entry["tweet_id"] = str(tweet_id or "")
                    entry["content_sha256"] = str(content_sha256 or "")
                entry["cves"].update(parsed_cves)
                entry["signals"].update(signals)

        return tuple(
            ClusterSeed(
                item_key=entry["item_key"],
                dedup_cluster_id=entry["dedup_cluster_id"],
                dedup_text=entry["dedup_text"],
                tweet_id=entry["tweet_id"],
                content_sha256=entry["content_sha256"],
                extracted_cves=tuple(sorted(entry["cves"])),
                signal_tokens=frozenset(entry["signals"]),
            )
            for entry in clusters.values()
        )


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
                    """
                    SELECT delivery_id, run_id, report_path, summary_json, summary_message_id, document_message_id, status, last_error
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

    def requeue_ambiguous(self) -> None:
        """Return ambiguous deliveries to the pending set so the next drain retries them.

        A transport error may have reached Telegram before the receipt was
        recorded, so retry is at-least-once: expect a possible duplicate
        summary or document, never a silently lost alert. Client errors stay
        failed: they never succeed on retry.
        """
        try:
            with self._session() as connection:
                connection.execute(
                    """
                    UPDATE delivery_outbox
                    SET status = ?, updated_at = ?
                    WHERE status = ?
                    """,
                    (_PENDING_STATUS, _utc_now(), _AMBIGUOUS_STATUS),
                )
        except sqlite3.Error as error:
            raise _raise_state_error("ambiguous delivery requeue", error) from error

    def _fetch_delivery(self, delivery_id: str) -> tuple[Any, ...] | None:
        try:
            with self._session() as connection:
                row = connection.execute(
                    """
                    SELECT delivery_id, run_id, report_path, summary_json, summary_message_id, document_message_id, status, last_error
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
        first_seen_at=_parse_timestamp(row[1]),
        last_seen_at=_parse_timestamp(row[2]),
        identity_keys=tuple(json.loads(row[3])),
        current_facts=_facts_from_json(row[4]),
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
        from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
        self.alerts = SQLiteAlertTracker(path)

    def initialize(self) -> None:
        try:
            with closing(self._open()) as connection:
                existing = connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                    " AND name = 'schema_metadata'"
                ).fetchone()
                if existing is not None:
                    version = connection.execute("SELECT version FROM schema_metadata").fetchone()
                    if version is not None and int(version[0]) == 1:
                        self._upgrade_v1(connection)
                    elif version is not None and int(version[0]) == 2:
                        self._upgrade_v2(connection)
                    elif version is not None and int(version[0]) == 3:
                        self._upgrade_v3(connection)
                    elif version is not None and int(version[0]) == 4:
                        self._upgrade_v4(connection)
                    elif version is not None and int(version[0]) == 5:
                        self._upgrade_v5(connection)
                    elif version is not None and int(version[0]) == 6:
                        self._upgrade_v6(connection)
                    else:
                        self._verify_schema_version(connection)
                    connection.execute(_RAW_MESSAGES_CREATE_SQL)
                    for statement in ATOMIC_ITEMS_STATEMENTS:
                        connection.execute(statement)
                    from mbi.adapters.state.alert_tracker import ensure_sent_messages_table
                    ensure_sent_messages_table(connection)
                    self._backfill_rule_state()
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
                self._backfill_rule_state()
        except sqlite3.Error as error:
            raise _raise_state_error("store initialization", error) from error

    def _backfill_rule_state(self) -> None:
        from mbi.adapters.state.sqlite_migration import backfill_rule_state

        backfill_rule_state(self.path, _ensure_schema=False)

    @staticmethod
    def _upgrade_v1(connection: sqlite3.Connection) -> None:
        """Upgrade the shipped v1 schema atomically; legacy event_type is not copied."""
        try:
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DROP INDEX IF EXISTS incident_event_time")
            connection.execute(SCHEMA_STATEMENTS[3].replace("incidents(", "incidents_v2(", 1))
            connection.execute(
                """INSERT INTO incidents_v2(incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json)
                   SELECT incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json
                   FROM incidents"""
            )
            connection.execute("DROP TABLE incidents")
            connection.execute("ALTER TABLE incidents_v2 RENAME TO incidents")
            for statement in SCHEMA_STATEMENTS[7:10]:
                connection.execute(statement)
            connection.execute("CREATE INDEX incident_last_seen ON incidents(last_seen_at)")
            connection.execute("CREATE INDEX incident_rule_last_seen ON incident_rule_state(rule_id, last_seen_at)")
            connection.execute("UPDATE schema_metadata SET version = 3")
            connection.execute("COMMIT")
            connection.execute("PRAGMA foreign_keys = ON")
        except sqlite3.Error as error:
            connection.execute("ROLLBACK")
            connection.execute("PRAGMA foreign_keys = ON")
            raise StateError(f"schema migration v1 to v{SCHEMA_VERSION} failed: {error}") from error

        SQLiteOperationalStore._upgrade_v3(connection)

    @staticmethod
    def _upgrade_v2(connection: sqlite3.Connection) -> None:
        """Add per-rule exact identity to the v2 rule state table."""
        try:
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("ALTER TABLE incident_rule_state ADD COLUMN identity_json TEXT NOT NULL DEFAULT '{}'")
            connection.execute("UPDATE schema_metadata SET version = 3")
            connection.execute("COMMIT")
            connection.execute("PRAGMA foreign_keys = ON")
        except sqlite3.Error as error:
            connection.execute("ROLLBACK")
            connection.execute("PRAGMA foreign_keys = ON")
            raise StateError(f"schema migration v2 to v3 failed: {error}") from error

        SQLiteOperationalStore._upgrade_v3(connection)

    @staticmethod
    def _upgrade_v3(connection: sqlite3.Connection) -> None:
        """Repair v3 child foreign keys that a table rename redirected to incidents_v1."""
        try:
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.execute("BEGIN IMMEDIATE")
            for index, temporary in ((4, "observations_v4"), (5, "incident_revisions_v4")):
                original = "observations" if index == 4 else "incident_revisions"
                connection.execute(SCHEMA_STATEMENTS[index].replace(f"{original}(", f"{temporary}(", 1))
                if temporary == "observations_v4":
                    connection.execute("INSERT INTO observations_v4 SELECT * FROM observations")
                else:
                    connection.execute("INSERT INTO incident_revisions_v4 SELECT * FROM incident_revisions")
                connection.execute(f"DROP TABLE {original}")
                connection.execute(f"ALTER TABLE {temporary} RENAME TO {original}")
            connection.execute("CREATE INDEX observation_incident ON observations(incident_id)")
            connection.execute("UPDATE schema_metadata SET version = 4")
            connection.execute("COMMIT")
            connection.execute("PRAGMA foreign_keys = ON")
        except sqlite3.Error as error:
            connection.execute("ROLLBACK")
            connection.execute("PRAGMA foreign_keys = ON")
            raise StateError(f"schema migration v3 to v{SCHEMA_VERSION} failed: {error}") from error

        SQLiteOperationalStore._upgrade_v4(connection)

    @staticmethod
    def _upgrade_v4(connection: sqlite3.Connection) -> None:
        """Merge old rule-owned copies of the same Telegram observation."""
        try:
            connection.execute("BEGIN IMMEDIATE")
            message_ids = connection.execute(
                """SELECT message_id FROM incident_sources
                   GROUP BY message_id HAVING COUNT(DISTINCT incident_id) > 1"""
            ).fetchall()
            for (message_id,) in message_ids:
                incident_ids = tuple(row[0] for row in connection.execute(
                    "SELECT incident_id FROM incident_sources WHERE message_id = ? ORDER BY incident_id",
                    (message_id,),
                ))
                observed = connection.execute(
                    "SELECT incident_id FROM observations WHERE message_id = ?", (message_id,)
                ).fetchone()
                canonical = observed[0] if observed is not None and observed[0] in incident_ids else incident_ids[0]
                duplicates = tuple(item for item in incident_ids if item != canonical)
                dup_ph = ",".join("?" for _ in incident_ids)
                dup_sql = f"SELECT MIN(first_seen_at), MAX(last_seen_at) FROM incidents WHERE incident_id IN ({dup_ph})"  # nosec B608
                first_seen_at, last_seen_at = connection.execute(
                    dup_sql,
                    incident_ids,
                ).fetchone()
                connection.execute(
                    "UPDATE incidents SET first_seen_at = ?, last_seen_at = ? WHERE incident_id = ?",
                    (first_seen_at, last_seen_at, canonical),
                )
                for duplicate in duplicates:
                    rule_states = connection.execute(
                        """SELECT rule_id, first_seen_at, last_seen_at, identity_json
                           FROM incident_rule_state WHERE incident_id = ?""",
                        (duplicate,),
                    ).fetchall()
                    for rule_id, first_seen, last_seen, identity_json in rule_states:
                        connection.execute(
                            """INSERT INTO incident_rule_state
                               (incident_id, rule_id, first_seen_at, last_seen_at, identity_json)
                               VALUES (?, ?, ?, ?, ?)
                               ON CONFLICT(incident_id, rule_id) DO UPDATE SET
                               first_seen_at = MIN(first_seen_at, excluded.first_seen_at),
                               last_seen_at = MAX(last_seen_at, excluded.last_seen_at),
                               identity_json = CASE WHEN excluded.identity_json != '{}' THEN excluded.identity_json ELSE identity_json END""",
                            (canonical, rule_id, first_seen, last_seen, identity_json),
                        )
                    connection.execute(
                        """INSERT OR IGNORE INTO incident_sources
                           (incident_id, message_id, canonical_url, source_role)
                           SELECT ?, message_id, canonical_url, source_role
                           FROM incident_sources WHERE incident_id = ?""",
                        (canonical, duplicate),
                    )
                    connection.execute("UPDATE observations SET incident_id = ? WHERE incident_id = ?", (canonical, duplicate))
                    connection.execute("UPDATE incident_revisions SET incident_id = ? WHERE incident_id = ?", (canonical, duplicate))
                    connection.execute("UPDATE observation_rule_decisions SET incident_id = ? WHERE incident_id = ?", (canonical, duplicate))
                    connection.execute("DELETE FROM incident_sources WHERE incident_id = ?", (duplicate,))
                    connection.execute("DELETE FROM incident_rule_state WHERE incident_id = ?", (duplicate,))
                    connection.execute("DELETE FROM incidents WHERE incident_id = ?", (duplicate,))
            connection.execute("UPDATE schema_metadata SET version = 5")
            connection.execute("COMMIT")
        except sqlite3.Error as error:
            connection.execute("ROLLBACK")
            raise StateError(f"schema migration v4 to v{SCHEMA_VERSION} failed: {error}") from error

        SQLiteOperationalStore._upgrade_v5(connection)

    @staticmethod
    def _upgrade_v5(connection: sqlite3.Connection) -> None:
        """Add incident_identities and incident_semantic_vectors tables and indexes, backfill from incidents."""
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS incident_identities(
                    incident_id TEXT NOT NULL,
                    identity_key TEXT NOT NULL,
                    rule_id TEXT NOT NULL DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    PRIMARY KEY(incident_id, identity_key, rule_id),
                    FOREIGN KEY(incident_id) REFERENCES incidents(incident_id) ON DELETE CASCADE
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS incident_semantic_vectors(
                    incident_id TEXT PRIMARY KEY,
                    text_content TEXT NOT NULL,
                    vector_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(incident_id) REFERENCES incidents(incident_id) ON DELETE CASCADE
                )
                """
            )
            connection.execute("CREATE INDEX IF NOT EXISTS idx_incident_identities_key ON incident_identities(identity_key)")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_incident_identities_rule ON incident_identities(rule_id, identity_key)")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_incident_identities_incident ON incident_identities(incident_id)")

            rows = connection.execute("SELECT incident_id, first_seen_at, last_seen_at, identity_json FROM incidents").fetchall()
            for inc_id, first_seen, last_seen, id_json in rows:
                try:
                    keys = json.loads(id_json) if id_json else []
                    if isinstance(keys, list):
                        for k in keys:
                            if k and isinstance(k, str):
                                connection.execute(
                                    """INSERT OR IGNORE INTO incident_identities
                                       (incident_id, identity_key, rule_id, first_seen_at, last_seen_at)
                                       VALUES (?, ?, '', ?, ?)""",
                                    (inc_id, k, first_seen, last_seen),
                                )
                except Exception:
                    pass

            rule_rows = connection.execute("SELECT incident_id, rule_id, first_seen_at, last_seen_at, identity_json FROM incident_rule_state").fetchall()
            for inc_id, rule_id, first_seen, last_seen, id_json in rule_rows:
                try:
                    mapped = json.loads(id_json) if id_json else {}
                    if isinstance(mapped, dict):
                        for val in mapped.values():
                            if val and isinstance(val, str):
                                connection.execute(
                                    """INSERT OR IGNORE INTO incident_identities
                                       (incident_id, identity_key, rule_id, first_seen_at, last_seen_at)
                                       VALUES (?, ?, ?, ?, ?)""",
                                    (inc_id, val, rule_id or '', first_seen, last_seen),
                                )
                except Exception:
                    pass

            connection.execute("UPDATE schema_metadata SET version = 6")
            connection.execute("COMMIT")
        except sqlite3.Error as error:
            connection.execute("ROLLBACK")
            raise StateError(f"schema migration v5 to v{SCHEMA_VERSION} failed: {error}") from error

        SQLiteOperationalStore._upgrade_v6(connection)

    @staticmethod
    def _upgrade_v6(connection: sqlite3.Connection) -> None:
        from mbi.adapters.state.workflow_schema import WORKFLOW_STATEMENTS
        connection.execute("BEGIN IMMEDIATE")
        try:
            for statement in WORKFLOW_STATEMENTS:
                for kind in ("TABLE", "INDEX", "TRIGGER"):
                    statement = statement.replace(f"CREATE {kind} ", f"CREATE {kind} IF NOT EXISTS ", 1)
                connection.execute(statement)
            connection.execute("UPDATE schema_metadata SET version = 7")
            connection.execute("COMMIT")
        except sqlite3.Error:
            connection.execute("ROLLBACK")
            raise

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


def _open_read_only(database: Path) -> sqlite3.Connection:
    """Open an existing database without any write permission.

    Raises StateError when the file is missing so read-only commands never
    create state as a side effect.
    """
    if not database.is_file():
        raise StateError(f"operational store database is missing: {database}")
    try:
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    except sqlite3.Error:
        try:
            connection = sqlite3.connect(f"file:{database}?mode=ro&immutable=1", uri=True)
        except sqlite3.Error as error:
            raise _raise_state_error("audit read", error) from error
    try:
        connection.execute("PRAGMA foreign_keys = ON")
    except sqlite3.Error:
        connection.close()
        raise
    return connection


@contextmanager
def _read_session(database: Path) -> Iterator[sqlite3.Connection]:
    with closing(_open_read_only(database)) as connection:
        yield connection


def read_checkpoint_message_id(database: Path) -> int | None:
    """Return the stored checkpoint message ID, if any."""
    if not database.is_file():
        return None
    with _read_session(database) as connection:
        row = connection.execute("SELECT message_id FROM checkpoint WHERE singleton = 1").fetchone()
    return int(row[0]) if row is not None and row[0] is not None else None


def read_observation_decision(database: Path, message_id: int) -> str | None:
    """Return the stored decision kind for one observation, if any."""
    try:
        with _read_session(database) as connection:
            row = connection.execute(
                "SELECT decision FROM observations WHERE message_id = ?",
                (message_id,),
            ).fetchone()
    except sqlite3.Error as error:
        raise _raise_state_error("observation decision read", error) from error
    return str(row[0]) if row is not None else None


def list_incident_status(
    database: Path, limit: int = STATUS_DEFAULT_LIMIT
) -> tuple[IncidentStatusEntry, ...]:
    """Return bounded incident summaries ordered by recency.

    Uses the ``incident_event_time`` index via ORDER BY last_seen_at DESC,
    incident_id ASC and never exposes raw message text.
    """
    bounded = clamp_audit_limit(limit)
    try:
        with _read_session(database) as connection:
            rows = connection.execute(
                """
                SELECT incident_id, first_seen_at, last_seen_at,
                       (SELECT COUNT(*) FROM incident_sources
                        WHERE incident_sources.incident_id = incidents.incident_id),
                       (SELECT COUNT(*) FROM incident_revisions
                        WHERE incident_revisions.incident_id = incidents.incident_id)
                FROM incidents
                ORDER BY last_seen_at DESC, incident_id ASC
                LIMIT ?
                """,
                (bounded,),
            ).fetchall()
    except sqlite3.Error as error:
        raise _raise_state_error("incident status read", error) from error
    return tuple(
        IncidentStatusEntry(
            incident_id=str(row[0]),
            first_seen_at=_parse_timestamp(str(row[1])),
            last_seen_at=_parse_timestamp(str(row[2])),
            observation_count=int(row[3]),
            revision_count=int(row[4]),
        )
        for row in rows
    )


def read_incident_detail(database: Path, incident_id: str) -> IncidentDetail | None:
    """Return exact-match incident detail with bounded related IDs."""
    try:
        with _read_session(database) as connection:
            row = connection.execute(
                """
                SELECT incident_id, first_seen_at,
                       last_seen_at, identity_json, current_facts_json
                FROM incidents
                WHERE incident_id = ?
                """,
                (incident_id,),
            ).fetchone()
            if row is None:
                return None
            observation_rows = connection.execute(
                """
                SELECT message_id FROM incident_sources
                WHERE incident_id = ?
                ORDER BY message_id ASC
                LIMIT ?
                """,
                (incident_id, STATUS_MAX_LIMIT),
            ).fetchall()
            revision_rows = connection.execute(
                """
                SELECT revision_id FROM incident_revisions
                WHERE incident_id = ?
                ORDER BY observed_at ASC, revision_id ASC
                LIMIT ?
                """,
                (incident_id, STATUS_MAX_LIMIT),
            ).fetchall()
    except sqlite3.Error as error:
        raise _raise_state_error("incident detail read", error) from error
    return IncidentDetail(
        incident=_incident_from_row(row),
        observation_ids=tuple(int(item[0]) for item in observation_rows),
        revision_ids=tuple(str(item[0]) for item in revision_rows),
    )


def _audit_dict(audit_json: str, message_id: int) -> dict[str, Any]:
    try:
        audit = json.loads(audit_json)
    except json.JSONDecodeError as error:
        raise StateError(f"observation {message_id!r} has corrupt audit") from error
    if not isinstance(audit, dict):
        raise StateError(f"observation {message_id!r} has corrupt audit")
    return cast("dict[str, Any]", audit)


def explain_observation(database: Path, message_id: int) -> ObservationExplanation | None:
    """Return the auditable decision trail for one exact message ID."""
    try:
        with _read_session(database) as connection:
            row = connection.execute(
                "SELECT message_id, incident_id, decision, audit_json"
                " FROM observations WHERE message_id = ?",
                (message_id,),
            ).fetchone()
    except sqlite3.Error as error:
        raise _raise_state_error("observation explain read", error) from error
    if row is None:
        return None
    audit = _audit_dict(str(row[3]), int(row[0]))
    reason_codes = audit.get("reason_codes", ())
    candidate_ids = audit.get("candidate_ids", ())
    material_fact_types = audit.get("material_fact_types", ())
    confidence = audit.get("identity_confidence", 0.0)
    try:
        confidence_value = float(confidence)
    except (TypeError, ValueError):
        confidence_value = 0.0
    return ObservationExplanation(
        message_id=int(row[0]),
        incident_id=str(row[1]) if row[1] is not None else None,
        decision_kind=str(row[2]),
        reason_codes=tuple(str(code) for code in reason_codes)
        if isinstance(reason_codes, list)
        else (),
        identity_confidence=confidence_value,
        candidate_ids=tuple(str(item) for item in candidate_ids)
        if isinstance(candidate_ids, list)
        else (),
        material_fact_types=tuple(str(item) for item in material_fact_types)
        if isinstance(material_fact_types, list)
        else (),
    )


def read_outbox_counts(database: Path) -> OutboxStatusCounts:
    """Count pending/ambiguous outbox rows without sending anything."""
    try:
        with _read_session(database) as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) FROM delivery_outbox GROUP BY status"
            ).fetchall()
    except sqlite3.Error as error:
        raise _raise_state_error("outbox count read", error) from error
    counts = {str(status): int(total) for status, total in rows}
    return OutboxStatusCounts(
        pending=counts.get(_PENDING_STATUS, 0),
        ambiguous=counts.get(_AMBIGUOUS_STATUS, 0),
    )


def read_schema_version(database: Path) -> int | None:
    """Return the stored schema version, or None when unreadable."""
    try:
        with _read_session(database) as connection:
            row = connection.execute("SELECT version FROM schema_metadata").fetchone()
    except (sqlite3.Error, StateError):
        return None
    if row is None:
        return None
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return None


def run_integrity_check(database: Path) -> bool:
    """Return True only when ``PRAGMA integrity_check`` reports ``ok``."""
    try:
        with _read_session(database) as connection:
            rows = connection.execute("PRAGMA integrity_check").fetchall()
    except (sqlite3.Error, StateError):
        return False
    return len(rows) == 1 and str(rows[0][0]).lower() == "ok"


def abandoned_migration_file(database: Path) -> Path | None:
    """Return the staged migration path when a migration was abandoned."""
    staged = database.with_name(f"{database.name}.migrating")
    return staged if staged.exists() else None


class SQLiteIncidentAuditReader:
    """Read-only audit surface over one SQLite database file."""

    def __init__(self, database: Path) -> None:
        self._database = database

    def list_status(self, limit: int = STATUS_DEFAULT_LIMIT) -> tuple[IncidentStatusEntry, ...]:
        return list_incident_status(self._database, limit)

    def get_detail(self, incident_id: str) -> IncidentDetail | None:
        return read_incident_detail(self._database, incident_id)

    def explain_observation(self, message_id: int) -> ObservationExplanation | None:
        return explain_observation(self._database, message_id)

    def outbox_counts(self) -> OutboxStatusCounts:
        return read_outbox_counts(self._database)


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
    from mbi.application.incident_ports import (
        DeliveryOutboxRepository,
        IncidentAuditReader,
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
    _audit_reader_protocol_check: IncidentAuditReader = SQLiteIncidentAuditReader(Path())


__all__ = [
    "SQLiteCheckpointRepository",
    "SQLiteDeliveryOutboxRepository",
    "SQLiteIncidentAuditReader",
    "SQLiteIncidentRepository",
    "SQLiteOperationalStore",
    "SQLiteOperationalUnitOfWork",
    "SQLiteRunRepository",
    "abandoned_migration_file",
    "clamp_audit_limit",
    "explain_observation",
    "list_incident_status",
    "read_checkpoint_message_id",
    "read_incident_detail",
    "read_observation_decision",
    "read_outbox_counts",
    "read_schema_version",
    "run_integrity_check",
]
