"""SQLite-backed tracker for published incident alerts and thread continuity."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("mbi.adapters.state.alert_tracker")


def ensure_alert_tracker_table(connection: sqlite3.Connection) -> None:
    """Ensure the published alerts tracker table exists in state store."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS incident_published_alerts ("
        "incident_id TEXT NOT NULL, "
        "telegram_message_id INTEGER NOT NULL, "
        "alert_type TEXT NOT NULL, "
        "published_at TEXT NOT NULL, "
        "PRIMARY KEY(incident_id, telegram_message_id))"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_incident_published_alerts ON incident_published_alerts(incident_id, alert_type)"
    )


class SQLiteAlertTracker:
    """Tracks published alert message IDs to support thread replies on incident updates."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    def record_alert(
        self, incident_id: str, telegram_message_id: int, alert_type: str = "new"
    ) -> None:
        try:
            conn = sqlite3.connect(str(self.db_path))
            with conn:
                ensure_alert_tracker_table(conn)
                published_at = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    "INSERT OR REPLACE INTO incident_published_alerts "
                    "(incident_id, telegram_message_id, alert_type, published_at) "
                    "VALUES (?, ?, ?, ?)",
                    (incident_id, telegram_message_id, alert_type, published_at),
                )
            conn.close()
        except Exception as exc:
            logger.warning(
                "[alert_tracker] Failed to record published alert for %s: %s", incident_id, exc
            )

    def get_initial_alert_message_id(self, incident_id: str) -> int | None:
        try:
            conn = sqlite3.connect(str(self.db_path))
            ensure_alert_tracker_table(conn)
            row = conn.execute(
                "SELECT telegram_message_id FROM incident_published_alerts "
                "WHERE incident_id = ? AND alert_type = 'new' "
                "ORDER BY rowid ASC LIMIT 1",
                (incident_id,),
            ).fetchone()
            conn.close()
            if row and row[0]:
                return int(row[0])
        except Exception as exc:
            logger.warning(
                "[alert_tracker] Failed to get initial alert message id for %s: %s",
                incident_id,
                exc,
            )
        return None


def record_published_alert(
    db_path: Path | str, incident_id: str, telegram_message_id: int, alert_type: str = "new"
) -> None:
    SQLiteAlertTracker(db_path).record_alert(incident_id, telegram_message_id, alert_type)


def get_initial_alert_message_id(db_path: Path | str, incident_id: str) -> int | None:
    return SQLiteAlertTracker(db_path).get_initial_alert_message_id(incident_id)


__all__ = [
    "SQLiteAlertTracker",
    "ensure_alert_tracker_table",
    "record_published_alert",
    "get_initial_alert_message_id",
]
