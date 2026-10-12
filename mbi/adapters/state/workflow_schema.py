"""Additive workflow schema. Legacy incidents start read; new changes are sequenced."""

WORKFLOW_STATEMENTS = (
    "CREATE TABLE incident_changes(sequence INTEGER PRIMARY KEY AUTOINCREMENT, incident_id TEXT NOT NULL, kind TEXT NOT NULL, changed_at TEXT NOT NULL)",
    "CREATE INDEX workflow_changes_incident ON incident_changes(incident_id, sequence)",
    "CREATE TABLE incident_reads(incident_id TEXT PRIMARY KEY, sequence INTEGER NOT NULL)",
    "CREATE TABLE observation_reviews(review_id INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL, version TEXT NOT NULL)",
    "CREATE INDEX workflow_reviews_message ON observation_reviews(message_id, review_id)",
    "CREATE TABLE incident_operations(operation_id TEXT PRIMARY KEY, kind TEXT NOT NULL, args_json TEXT NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL, undone_at TEXT)",
    "CREATE TABLE incident_redirects(source_id TEXT PRIMARY KEY, target_id TEXT NOT NULL)",
    """CREATE TRIGGER workflow_created AFTER INSERT ON incidents BEGIN
       INSERT INTO incident_changes(incident_id,kind,changed_at) VALUES(NEW.incident_id,'created',strftime('%Y-%m-%dT%H:%M:%fZ','now')); END""",
    """CREATE TRIGGER workflow_facts AFTER UPDATE OF current_facts_json ON incidents
       WHEN OLD.current_facts_json != NEW.current_facts_json BEGIN
       INSERT INTO incident_changes(incident_id,kind,changed_at) VALUES(NEW.incident_id,'facts_changed',strftime('%Y-%m-%dT%H:%M:%fZ','now')); END""",
    """CREATE TRIGGER workflow_revision AFTER INSERT ON incident_revisions BEGIN
       INSERT INTO incident_changes(incident_id,kind,changed_at) VALUES(NEW.incident_id,'revision',strftime('%Y-%m-%dT%H:%M:%fZ','now')); END""",
)
