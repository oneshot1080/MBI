"""SQLite schema definition for the operational store."""

from __future__ import annotations

from mbi.adapters.state.alert_tracker import TELEGRAM_SENT_MESSAGES_STATEMENTS
from mbi.adapters.state.workflow_schema import WORKFLOW_STATEMENTS

SCHEMA_VERSION = 7

PRAGMAS: tuple[str, ...] = (
    "PRAGMA foreign_keys = ON",
    "PRAGMA busy_timeout = 15000",
    "PRAGMA journal_mode = WAL",
)

SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE schema_metadata(version INTEGER NOT NULL)
    """,
    """
    CREATE TABLE checkpoint(
        singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
        message_id INTEGER NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE runs(
        run_id TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE incidents(
        incident_id TEXT PRIMARY KEY,
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        identity_json TEXT NOT NULL,
        current_facts_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE observations(
        message_id INTEGER PRIMARY KEY,
        incident_id TEXT,
        features_json TEXT NOT NULL,
        decision TEXT NOT NULL,
        audit_json TEXT NOT NULL,
        FOREIGN KEY(incident_id) REFERENCES incidents(incident_id)
    )
    """,
    """
    CREATE TABLE incident_revisions(
        revision_id TEXT PRIMARY KEY,
        incident_id TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        material_facts_json TEXT NOT NULL,
        source_message_id INTEGER NOT NULL,
        FOREIGN KEY(incident_id) REFERENCES incidents(incident_id)
    )
    """,
    """
    CREATE TABLE incident_sources(
        incident_id TEXT NOT NULL,
        message_id INTEGER NOT NULL,
        canonical_url TEXT,
        source_role TEXT NOT NULL,
        PRIMARY KEY(incident_id, message_id)
    )
    """,
    """
    CREATE TABLE rule_policy_snapshots(
        policy_hash TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE incident_rule_state(
        incident_id TEXT NOT NULL,
        rule_id TEXT NOT NULL,
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        identity_json TEXT NOT NULL DEFAULT '{}',
        PRIMARY KEY(incident_id, rule_id),
        FOREIGN KEY(incident_id) REFERENCES incidents(incident_id)
    )
    """,
    """
    CREATE TABLE observation_rule_decisions(
        message_id INTEGER NOT NULL,
        rule_id TEXT NOT NULL,
        incident_id TEXT,
        policy_hash TEXT NOT NULL,
        decision_kind TEXT NOT NULL,
        reason_codes_json TEXT NOT NULL,
        PRIMARY KEY(message_id, rule_id),
        FOREIGN KEY(message_id) REFERENCES observations(message_id),
        FOREIGN KEY(incident_id) REFERENCES incidents(incident_id),
        FOREIGN KEY(policy_hash) REFERENCES rule_policy_snapshots(policy_hash)
    )
    """,
    """
    CREATE TABLE delivery_outbox(
        delivery_id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        report_path TEXT NOT NULL,
        summary_json TEXT NOT NULL,
        summary_message_id INTEGER,
        document_message_id INTEGER,
        status TEXT NOT NULL,
        last_error TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE incident_identities(
        incident_id TEXT NOT NULL,
        identity_key TEXT NOT NULL,
        rule_id TEXT NOT NULL DEFAULT '',
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        PRIMARY KEY(incident_id, identity_key, rule_id),
        FOREIGN KEY(incident_id) REFERENCES incidents(incident_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE incident_semantic_vectors(
        incident_id TEXT PRIMARY KEY,
        text_content TEXT NOT NULL,
        vector_json TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(incident_id) REFERENCES incidents(incident_id) ON DELETE CASCADE
    )
    """,
    """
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
    """,
    "CREATE INDEX incident_last_seen ON incidents(last_seen_at)",
    "CREATE INDEX incident_rule_last_seen ON incident_rule_state(rule_id, last_seen_at)",
    "CREATE INDEX observation_incident ON observations(incident_id)",
    "CREATE INDEX outbox_status ON delivery_outbox(status, updated_at)",
    "CREATE INDEX idx_incident_identities_key ON incident_identities(identity_key)",
    "CREATE INDEX idx_incident_identities_rule ON incident_identities(rule_id, identity_key)",
    "CREATE INDEX idx_incident_identities_incident ON incident_identities(incident_id)",
    "CREATE INDEX IF NOT EXISTS idx_observations_decision_inc ON observations(decision, incident_id, message_id)",
)

SCHEMA_STATEMENTS += WORKFLOW_STATEMENTS + TELEGRAM_SENT_MESSAGES_STATEMENTS

__all__ = ["PRAGMAS", "SCHEMA_STATEMENTS", "SCHEMA_VERSION"]
