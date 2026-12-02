"""SQLite-backed tracker for published incident alerts, thread continuity, and Telegram sent archive."""

from __future__ import annotations

import html
import json
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("mbi.adapters.state.alert_tracker")

_HTML_TAG_RE = re.compile(r"<[^>]+>")

TELEGRAM_SENT_MESSAGES_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS telegram_sent_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id TEXT NOT NULL DEFAULT '',
        telegram_message_id INTEGER NOT NULL,
        reply_to_message_id INTEGER,
        message_kind TEXT NOT NULL,
        incident_id TEXT,
        title TEXT NOT NULL DEFAULT '',
        content_html TEXT NOT NULL DEFAULT '',
        attachment_filename TEXT,
        attachment_content TEXT,
        status TEXT NOT NULL DEFAULT 'sent',
        error_detail TEXT,
        sent_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_telegram_sent_messages_sent_at ON telegram_sent_messages(sent_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_telegram_sent_messages_kind ON telegram_sent_messages(message_kind, sent_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_telegram_sent_messages_incident ON telegram_sent_messages(incident_id, sent_at DESC)",
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_telegram_sent_messages_dedup "
        "ON telegram_sent_messages(chat_id, telegram_message_id, message_kind) "
        "WHERE telegram_message_id > 0"
    ),
)


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    text = _HTML_TAG_RE.sub(" ", raw)
    text = html.unescape(text)
    return " ".join(text.split())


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
        "CREATE INDEX IF NOT EXISTS idx_incident_published_alerts "
        "ON incident_published_alerts(incident_id, alert_type)"
    )


def ensure_sent_messages_table(connection: sqlite3.Connection) -> None:
    """Ensure the full Telegram sent messages archive table and indexes exist."""
    for statement in TELEGRAM_SENT_MESSAGES_STATEMENTS:
        connection.execute(statement)


def ensure_auto_report_table(connection: sqlite3.Connection) -> None:
    """Ensure the idempotent auto_report_deliveries table exists in state store."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS auto_report_deliveries ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "incident_id TEXT NOT NULL, "
        "report_type TEXT NOT NULL, "
        "status TEXT NOT NULL, "
        "file_path TEXT, "
        "telegram_message_id INTEGER, "
        "reply_to_message_id INTEGER, "
        "error TEXT, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL, "
        "UNIQUE(incident_id, report_type))"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_auto_report_incident_status "
        "ON auto_report_deliveries(incident_id, status)"
    )


def _alert_type_to_kind(alert_type: str) -> str:
    norm = (alert_type or "new").strip().lower()
    if norm in ("new", "realtime_new"):
        return "realtime_new"
    if norm in ("update", "realtime_update"):
        return "realtime_update"
    return norm or "realtime_new"


def _record_sent_row(
    conn: sqlite3.Connection,
    *,
    telegram_message_id: int,
    message_kind: str,
    chat_id: str = "",
    reply_to_message_id: int | None = None,
    incident_id: str | None = None,
    title: str = "",
    content_html: str = "",
    attachment_filename: str | None = None,
    attachment_content: str | None = None,
    status: str = "sent",
    error_detail: str | None = None,
    sent_at: str | None = None,
) -> int | None:
    ensure_sent_messages_table(conn)
    ts = sent_at or datetime.now(timezone.utc).isoformat()
    clean_chat = str(chat_id or "").strip()
    clean_kind = str(message_kind or "realtime_new").strip()
    clean_title = (title or "").strip()
    if not clean_title and content_html:
        clean_title = _strip_html(content_html)[:160]
    if not clean_title and attachment_filename:
        clean_title = attachment_filename

    if telegram_message_id and telegram_message_id > 0:
        existing = conn.execute(
            "SELECT id, content_html, attachment_content FROM telegram_sent_messages "
            "WHERE chat_id = ? AND telegram_message_id = ? AND message_kind = ? LIMIT 1",
            (clean_chat, int(telegram_message_id), clean_kind),
        ).fetchone()
        if existing is not None:
            row_id, prev_html, prev_attach = existing
            next_html = content_html if content_html else (prev_html or "")
            next_attach = attachment_content if attachment_content is not None else prev_attach
            conn.execute(
                "UPDATE telegram_sent_messages SET "
                "reply_to_message_id = COALESCE(?, reply_to_message_id), "
                "incident_id = COALESCE(?, incident_id), "
                "title = CASE WHEN ? != '' THEN ? ELSE title END, "
                "content_html = ?, "
                "attachment_filename = COALESCE(?, attachment_filename), "
                "attachment_content = ?, "
                "status = ?, "
                "error_detail = COALESCE(?, error_detail) "
                "WHERE id = ?",
                (
                    reply_to_message_id,
                    incident_id,
                    clean_title,
                    clean_title,
                    next_html,
                    attachment_filename,
                    next_attach,
                    status,
                    error_detail,
                    row_id,
                ),
            )
            return int(row_id)

    cur = conn.execute(
        "INSERT INTO telegram_sent_messages ("
        "chat_id, telegram_message_id, reply_to_message_id, message_kind, incident_id, "
        "title, content_html, attachment_filename, attachment_content, status, error_detail, sent_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            clean_chat,
            int(telegram_message_id or 0),
            int(reply_to_message_id) if reply_to_message_id else None,
            clean_kind,
            incident_id,
            clean_title,
            content_html or "",
            attachment_filename,
            attachment_content,
            status or "sent",
            error_detail,
            ts,
        ),
    )
    return int(cur.lastrowid) if cur.lastrowid is not None else None


def record_sent_telegram_message(
    db_path: Path | str,
    *,
    telegram_message_id: int,
    message_kind: str,
    chat_id: str = "",
    reply_to_message_id: int | None = None,
    incident_id: str | None = None,
    title: str = "",
    content_html: str = "",
    attachment_filename: str | None = None,
    attachment_content: str | None = None,
    status: str = "sent",
    error_detail: str | None = None,
    sent_at: str | None = None,
) -> int | None:
    """Persist an outbound Telegram message to the profile SQLite operational store."""
    try:
        conn = sqlite3.connect(str(db_path))
        with conn:
            row_id = _record_sent_row(
                conn,
                telegram_message_id=telegram_message_id,
                message_kind=message_kind,
                chat_id=chat_id,
                reply_to_message_id=reply_to_message_id,
                incident_id=incident_id,
                title=title,
                content_html=content_html,
                attachment_filename=attachment_filename,
                attachment_content=attachment_content,
                status=status,
                error_detail=error_detail,
                sent_at=sent_at,
            )
        conn.close()
        return row_id
    except Exception as exc:
        logger.warning(
            "[alert_tracker] Failed to record sent Telegram message (kind=%s, msg_id=%s): %s",
            message_kind,
            telegram_message_id,
            exc,
        )
        return None


def _derive_incident_title(conn: sqlite3.Connection, incident_id: str) -> str:
    try:
        row = conn.execute(
            "SELECT identity_json, current_facts_json FROM incidents WHERE incident_id = ?",
            (incident_id,),
        ).fetchone()
    except sqlite3.Error:
        return ""
    if not row:
        return ""
    ident_raw, facts_raw = row
    keys: list[str] = []
    try:
        parsed = json.loads(ident_raw or "[]")
        if isinstance(parsed, list):
            keys = [str(k).strip() for k in parsed if str(k).strip()]
        elif isinstance(parsed, dict):
            keys = [str(k).strip() for k in (parsed.get("keys") or []) if str(k).strip()]
    except Exception:
        pass
    fact_summary = ""
    try:
        facts = json.loads(facts_raw or "[]")
        if isinstance(facts, list):
            for item in facts:
                if isinstance(item, dict) and item.get("value"):
                    val = str(item["value"]).strip()
                    if len(val) >= 12:
                        fact_summary = val
                        break
    except Exception:
        pass
    prefix = " · ".join(keys[:2])
    if prefix and fact_summary:
        return f"{prefix} — {fact_summary}"[:160]
    return (prefix or fact_summary)[:160]


def backfill_sent_messages_from_alert_tracker(db_path: Path | str) -> int:
    """Import historical incident_published_alerts metadata rows into telegram_sent_messages."""
    path = Path(db_path)
    if not path.is_file():
        return 0
    inserted = 0
    conn = sqlite3.connect(str(path))
    try:
        with conn:
            ensure_sent_messages_table(conn)
            has_legacy = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='incident_published_alerts'"
            ).fetchone()
            if not has_legacy:
                return 0
            rows = conn.execute(
                "SELECT incident_id, telegram_message_id, alert_type, published_at "
                "FROM incident_published_alerts ORDER BY published_at ASC, rowid ASC"
            ).fetchall()
            for inc_id, msg_id, alert_type, published_at in rows:
                kind = _alert_type_to_kind(str(alert_type or "new"))
                exists = conn.execute(
                    "SELECT 1 FROM telegram_sent_messages "
                    "WHERE telegram_message_id = ? AND message_kind = ? LIMIT 1",
                    (int(msg_id), kind),
                ).fetchone()
                if exists:
                    continue
                title = _derive_incident_title(conn, str(inc_id)) or f"Cảnh báo sự cố {inc_id}"
                reply_to = None
                if kind == "realtime_update":
                    init_row = conn.execute(
                        "SELECT telegram_message_id FROM incident_published_alerts "
                        "WHERE incident_id = ? AND alert_type = 'new' ORDER BY rowid ASC LIMIT 1",
                        (str(inc_id),),
                    ).fetchone()
                    if init_row and init_row[0] and int(init_row[0]) != int(msg_id):
                        reply_to = int(init_row[0])
                conn.execute(
                    "INSERT INTO telegram_sent_messages ("
                    "chat_id, telegram_message_id, reply_to_message_id, message_kind, incident_id, "
                    "title, content_html, attachment_filename, attachment_content, status, error_detail, sent_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, 'sent', NULL, ?)",
                    ("", int(msg_id), reply_to, kind, str(inc_id), title, "", str(published_at)),
                )
                inserted += 1
    finally:
        conn.close()
    return inserted


def list_sent_telegram_messages(
    db_path: Path | str,
    *,
    query: str = "",
    kind: str = "all",
    incident_id: str = "",
    content_filter: str = "all",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Query paginated outbound Telegram messages with summary stats."""
    path = Path(db_path)
    if not path.is_file():
        return {
            "messages": [],
            "total": 0,
            "limit": limit,
            "offset": offset,
            "stats": {
                "total_all": 0,
                "with_content": 0,
                "metadata_only": 0,
                "by_kind": {},
                "latest_sent_at": None,
            },
        }

    # Ensure table exists and legacy alert IDs are visible without requiring manual migration.
    backfill_sent_messages_from_alert_tracker(path)

    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        ensure_sent_messages_table(conn)

        # Aggregate stats across all records
        total_all = conn.execute("SELECT COUNT(*) FROM telegram_sent_messages").fetchone()[0]
        with_content = conn.execute(
            "SELECT COUNT(*) FROM telegram_sent_messages "
            "WHERE TRIM(COALESCE(content_html, '')) != '' OR TRIM(COALESCE(attachment_content, '')) != ''"
        ).fetchone()[0]
        latest_row = conn.execute(
            "SELECT sent_at FROM telegram_sent_messages ORDER BY sent_at DESC, id DESC LIMIT 1"
        ).fetchone()
        by_kind_rows = conn.execute(
            "SELECT message_kind, COUNT(*) AS cnt FROM telegram_sent_messages GROUP BY message_kind"
        ).fetchall()
        by_kind = {str(r["message_kind"]): int(r["cnt"]) for r in by_kind_rows}

        clauses: list[str] = []
        params: list[Any] = []

        norm_kind = (kind or "all").strip().lower()
        if norm_kind and norm_kind != "all":
            if norm_kind == "realtime":
                clauses.append("message_kind IN ('realtime_new', 'realtime_update')")
            elif norm_kind == "digest":
                clauses.append(
                    "message_kind IN ('morning_digest', 'morning_digest_doc', 'evening_digest', 'evening_digest_doc')"
                )
            elif norm_kind == "attachment":
                clauses.append("attachment_filename IS NOT NULL AND TRIM(attachment_filename) != ''")
            else:
                clauses.append("message_kind = ?")
                params.append(norm_kind)

        norm_inc = (incident_id or "").strip()
        if norm_inc:
            clauses.append("incident_id = ?")
            params.append(norm_inc)

        norm_cf = (content_filter or "all").strip().lower()
        if norm_cf == "with_content":
            clauses.append(
                "(TRIM(COALESCE(content_html, '')) != '' OR TRIM(COALESCE(attachment_content, '')) != '')"
            )
        elif norm_cf == "metadata_only":
            clauses.append(
                "TRIM(COALESCE(content_html, '')) = '' AND TRIM(COALESCE(attachment_content, '')) = ''"
            )

        norm_q = (query or "").strip()
        if norm_q:
            like = f"%{norm_q}%"
            clauses.append(
                "(title LIKE ? OR content_html LIKE ? OR COALESCE(incident_id, '') LIKE ? "
                "OR COALESCE(attachment_filename, '') LIKE ? OR CAST(telegram_message_id AS TEXT) LIKE ?)"
            )
            params.extend([like, like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        total_filtered = conn.execute(
            f"SELECT COUNT(*) FROM telegram_sent_messages {where_sql}", params
        ).fetchone()[0]

        safe_limit = max(1, min(int(limit or 50), 200))
        safe_offset = max(0, int(offset or 0))
        rows = conn.execute(
            f"SELECT id, chat_id, telegram_message_id, reply_to_message_id, message_kind, "
            f"incident_id, title, content_html, attachment_filename, "
            f"(CASE WHEN TRIM(COALESCE(attachment_content, '')) != '' THEN 1 ELSE 0 END) AS has_attachment_content, "
            f"status, error_detail, sent_at "
            f"FROM telegram_sent_messages {where_sql} "
            f"ORDER BY sent_at DESC, id DESC LIMIT ? OFFSET ?",
            [*params, safe_limit, safe_offset],
        ).fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            raw_html = str(r["content_html"] or "")
            plain = _strip_html(raw_html)
            has_attach_content = bool(r["has_attachment_content"])
            items.append({
                "id": int(r["id"]),
                "chat_id": str(r["chat_id"] or ""),
                "telegram_message_id": int(r["telegram_message_id"] or 0),
                "reply_to_message_id": int(r["reply_to_message_id"]) if r["reply_to_message_id"] else None,
                "message_kind": str(r["message_kind"]),
                "incident_id": str(r["incident_id"]) if r["incident_id"] else None,
                "title": str(r["title"] or ""),
                "content_preview": plain[:220],
                "has_content": bool(raw_html.strip() or has_attach_content),
                "attachment_filename": str(r["attachment_filename"]) if r["attachment_filename"] else None,
                "has_attachment": bool(r["attachment_filename"] or has_attach_content),
                "status": str(r["status"] or "sent"),
                "error_detail": str(r["error_detail"]) if r["error_detail"] else None,
                "sent_at": str(r["sent_at"]),
            })

        return {
            "messages": items,
            "total": int(total_filtered),
            "limit": safe_limit,
            "offset": safe_offset,
            "stats": {
                "total_all": int(total_all),
                "with_content": int(with_content),
                "metadata_only": max(0, int(total_all) - int(with_content)),
                "by_kind": by_kind,
                "latest_sent_at": str(latest_row[0]) if latest_row and latest_row[0] else None,
            },
        }
    finally:
        conn.close()


def get_sent_telegram_message(db_path: Path | str, record_id: int) -> dict[str, Any] | None:
    """Fetch a single outbound Telegram message record including full HTML and attachment."""
    path = Path(db_path)
    if not path.is_file():
        return None
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        ensure_sent_messages_table(conn)
        r = conn.execute(
            "SELECT id, chat_id, telegram_message_id, reply_to_message_id, message_kind, "
            "incident_id, title, content_html, attachment_filename, attachment_content, "
            "status, error_detail, sent_at "
            "FROM telegram_sent_messages WHERE id = ?",
            (int(record_id),),
        ).fetchone()
        if not r:
            return None
        raw_html = str(r["content_html"] or "")
        attach_content = r["attachment_content"]
        return {
            "id": int(r["id"]),
            "chat_id": str(r["chat_id"] or ""),
            "telegram_message_id": int(r["telegram_message_id"] or 0),
            "reply_to_message_id": int(r["reply_to_message_id"]) if r["reply_to_message_id"] else None,
            "message_kind": str(r["message_kind"]),
            "incident_id": str(r["incident_id"]) if r["incident_id"] else None,
            "title": str(r["title"] or ""),
            "content_html": raw_html,
            "content_plain": _strip_html(raw_html),
            "has_content": bool(raw_html.strip() or (attach_content and str(attach_content).strip())),
            "attachment_filename": str(r["attachment_filename"]) if r["attachment_filename"] else None,
            "attachment_content": str(attach_content) if attach_content is not None else None,
            "has_attachment": bool(r["attachment_filename"] or attach_content),
            "status": str(r["status"] or "sent"),
            "error_detail": str(r["error_detail"]) if r["error_detail"] else None,
            "sent_at": str(r["sent_at"]),
        }
    finally:
        conn.close()


class SQLiteAlertTracker:
    """Tracks published alert message IDs to support thread replies on incident updates."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    def record_alert(
        self,
        incident_id: str,
        telegram_message_id: int,
        alert_type: str = "new",
        *,
        chat_id: str = "",
        reply_to_message_id: int | None = None,
        title: str = "",
        content_html: str = "",
        message_kind: str | None = None,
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
                _record_sent_row(
                    conn,
                    telegram_message_id=telegram_message_id,
                    message_kind=message_kind or _alert_type_to_kind(alert_type),
                    chat_id=chat_id,
                    reply_to_message_id=reply_to_message_id,
                    incident_id=incident_id,
                    title=title,
                    content_html=content_html,
                    status="sent",
                    sent_at=published_at,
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

    def get_published_texts(self, incident_id: str) -> list[str]:
        """Return plain-text bodies of all previously sent Telegram alerts for this incident."""
        try:
            conn = sqlite3.connect(str(self.db_path))
            ensure_sent_messages_table(conn)
            rows = conn.execute(
                "SELECT title, content_html FROM telegram_sent_messages "
                "WHERE incident_id = ? AND status = 'sent' "
                "ORDER BY id ASC",
                (incident_id,),
            ).fetchall()
            conn.close()
            texts: list[str] = []
            for title, content_html in rows:
                plain = _strip_html(str(content_html or "")) or str(title or "").strip()
                if plain:
                    texts.append(plain)
            return texts
        except Exception as exc:
            logger.debug("[alert_tracker] Failed to read published texts for %s: %s", incident_id, exc)
            return []

    def claim_auto_report(
        self,
        incident_id: str,
        report_type: str,
        *,
        reply_to_message_id: int | None = None,
        now_iso: str = "",
    ) -> bool:
        """Atomically claim an incident for auto-report generation if not pending or sent."""
        stamp = now_iso or datetime.now(timezone.utc).isoformat()
        conn = sqlite3.connect(str(self.db_path))
        try:
            with conn:
                ensure_auto_report_table(conn)
                existing = conn.execute(
                    "SELECT status FROM auto_report_deliveries "
                    "WHERE incident_id = ? AND status IN ('pending', 'sent')",
                    (incident_id,),
                ).fetchone()
                if existing is not None:
                    return False
                conn.execute(
                    "INSERT INTO auto_report_deliveries "
                    "(incident_id, report_type, status, reply_to_message_id, created_at, updated_at) "
                    "VALUES (?, ?, 'pending', ?, ?, ?) "
                    "ON CONFLICT(incident_id, report_type) DO UPDATE SET "
                    "status = 'pending', reply_to_message_id = excluded.reply_to_message_id, "
                    "error = NULL, updated_at = excluded.updated_at "
                    "WHERE auto_report_deliveries.status IN ('failed', 'skipped')",
                    (incident_id, report_type, reply_to_message_id, stamp, stamp),
                )
                return conn.total_changes > 0
        finally:
            conn.close()

    def mark_auto_report(
        self,
        incident_id: str,
        *,
        status: str,
        report_type: str | None = None,
        file_path: str | None = None,
        telegram_message_id: int | None = None,
        error: str | None = None,
        now_iso: str = "",
    ) -> None:
        """Update auto_report_deliveries status and metadata for an incident."""
        stamp = now_iso or datetime.now(timezone.utc).isoformat()
        conn = sqlite3.connect(str(self.db_path))
        try:
            with conn:
                ensure_auto_report_table(conn)
                if report_type is not None:
                    conn.execute(
                        "UPDATE auto_report_deliveries SET report_type = ?, status = ?, "
                        "file_path = COALESCE(?, file_path), "
                        "telegram_message_id = COALESCE(?, telegram_message_id), "
                        "error = ?, updated_at = ? WHERE incident_id = ?",
                        (report_type, status, file_path, telegram_message_id, error, stamp, incident_id),
                    )
                else:
                    conn.execute(
                        "UPDATE auto_report_deliveries SET status = ?, error = ?, updated_at = ? "
                        "WHERE incident_id = ?",
                        (status, error, stamp, incident_id),
                    )
        finally:
            conn.close()

    def count_auto_reports_for_date(self, date_prefix: str) -> int:
        """Count sent auto-reports whose created_at starts with YYYY-MM-DD."""
        conn = sqlite3.connect(str(self.db_path))
        try:
            with conn:
                ensure_auto_report_table(conn)
                row = conn.execute(
                    "SELECT COUNT(*) FROM auto_report_deliveries "
                    "WHERE status = 'sent' AND created_at LIKE ?",
                    (f"{date_prefix}%",),
                ).fetchone()
                return int(row[0]) if row and row[0] is not None else 0
        finally:
            conn.close()


def record_published_alert(
    db_path: Path | str,
    incident_id: str,
    telegram_message_id: int,
    alert_type: str = "new",
    *,
    chat_id: str = "",
    reply_to_message_id: int | None = None,
    title: str = "",
    content_html: str = "",
    message_kind: str | None = None,
) -> None:
    SQLiteAlertTracker(db_path).record_alert(
        incident_id,
        telegram_message_id,
        alert_type,
        chat_id=chat_id,
        reply_to_message_id=reply_to_message_id,
        title=title,
        content_html=content_html,
        message_kind=message_kind,
    )


def get_initial_alert_message_id(db_path: Path | str, incident_id: str) -> int | None:
    return SQLiteAlertTracker(db_path).get_initial_alert_message_id(incident_id)


__all__ = [
    "SQLiteAlertTracker",
    "TELEGRAM_SENT_MESSAGES_STATEMENTS",
    "backfill_sent_messages_from_alert_tracker",
    "ensure_alert_tracker_table",
    "ensure_auto_report_table",
    "ensure_sent_messages_table",
    "get_initial_alert_message_id",
    "get_sent_telegram_message",
    "list_sent_telegram_messages",
    "record_published_alert",
    "record_sent_telegram_message",
]
