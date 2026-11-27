"""State adapter service for manual incident operations (merge, split, detail)."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from typing import Any

from mbi.errors import StateError


def merge_incidents(
    db_path: Path,
    canonical_id: str,
    merge_ids: list[str],
    *, _connection: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Merge one or more incidents into a canonical incident.

    Atomically repoints observations, revisions, sources, and rule decisions,
    recalculates timebounds and facts, records a merge revision, and removes
    merged incident rows.
    """
    if not canonical_id:
        raise ValueError("canonical_id is required")
    unique_merge_ids = [mid for mid in dict.fromkeys(merge_ids) if mid != canonical_id]
    if not unique_merge_ids:
        raise ValueError("at least one distinct merge_id is required")

    all_ids = [canonical_id, *unique_merge_ids]
    placeholders = ",".join("?" for _ in all_ids)

    connection = _connection or sqlite3.connect(db_path, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        if _connection is None:
            connection.execute("BEGIN IMMEDIATE")

        # 1. Verify existence of canonical and merge incidents
        query = (
            f"SELECT incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json "  # nosec B608
            f"FROM incidents WHERE incident_id IN ({placeholders})"
        )
        rows = connection.execute(query, all_ids).fetchall()
        found_ids = {r[0] for r in rows}
        if canonical_id not in found_ids:
            raise StateError(f"canonical incident {canonical_id!r} not found")
        for mid in unique_merge_ids:
            if mid not in found_ids:
                raise StateError(f"merge incident {mid!r} not found")

        # 2. Compute combined timebounds
        first_seens = [r[1] for r in rows]
        last_seens = [r[2] for r in rows]
        merged_first_seen = min(first_seens)
        merged_last_seen = max(last_seens)

        # 3. Combine identities
        combined_identities: list[str] = []
        for r in rows:
            try:
                keys = json.loads(r[3]) if r[3] else []
                if isinstance(keys, list):
                    for k in keys:
                        if k and k not in combined_identities:
                            combined_identities.append(k)
            except Exception:
                pass

        # 4. Combine facts (deduplicate by type:value)
        combined_facts: list[dict[str, Any]] = []
        fact_keys_seen: set[str] = set()
        for r in rows:
            try:
                facts = json.loads(r[4]) if r[4] else []
                if isinstance(facts, list):
                    for f in facts:
                        if isinstance(f, dict):
                            fkey = f"{f.get('type')}:{f.get('value')}"
                            if fkey not in fact_keys_seen:
                                fact_keys_seen.add(fkey)
                                combined_facts.append(f)
            except Exception:
                pass

        # 5. Update canonical incident
        connection.execute(
            """
            UPDATE incidents
            SET first_seen_at = ?, last_seen_at = ?, identity_json = ?, current_facts_json = ?
            WHERE incident_id = ?
            """,
            (
                merged_first_seen,
                merged_last_seen,
                json.dumps(combined_identities),
                json.dumps(combined_facts),
                canonical_id,
            ),
        )

        # 6. Repoint child tables for merged incidents
        for mid in unique_merge_ids:
            # incident_sources (avoid primary key conflicts with canonical)
            sources = connection.execute(
                "SELECT message_id, canonical_url, source_role FROM incident_sources WHERE incident_id = ?",
                (mid,),
            ).fetchall()
            for msg_id, c_url, s_role in sources:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO incident_sources(incident_id, message_id, canonical_url, source_role)
                    VALUES (?, ?, ?, ?)
                    """,
                    (canonical_id, msg_id, c_url, s_role),
                )
            connection.execute("DELETE FROM incident_sources WHERE incident_id = ?", (mid,))

            # observations
            connection.execute(
                "UPDATE observations SET incident_id = ? WHERE incident_id = ?",
                (canonical_id, mid),
            )

            # incident_revisions
            connection.execute(
                "UPDATE incident_revisions SET incident_id = ? WHERE incident_id = ?",
                (canonical_id, mid),
            )

            # observation_rule_decisions
            connection.execute(
                "UPDATE observation_rule_decisions SET incident_id = ? WHERE incident_id = ?",
                (canonical_id, mid),
            )

            # incident_rule_state
            rule_states = connection.execute(
                "SELECT rule_id, first_seen_at, last_seen_at, identity_json FROM incident_rule_state WHERE incident_id = ?",
                (mid,),
            ).fetchall()
            for r_id, fs, ls, id_json in rule_states:
                connection.execute(
                    """
                    INSERT INTO incident_rule_state(incident_id, rule_id, first_seen_at, last_seen_at, identity_json)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(incident_id, rule_id) DO UPDATE SET
                      first_seen_at = MIN(first_seen_at, excluded.first_seen_at),
                      last_seen_at = MAX(last_seen_at, excluded.last_seen_at),
                      identity_json = CASE WHEN excluded.identity_json != '{}' THEN excluded.identity_json ELSE identity_json END
                    """,
                    (canonical_id, r_id, fs, ls, id_json),
                )
            connection.execute("DELETE FROM incident_rule_state WHERE incident_id = ?", (mid,))

            # incident_identities (if exists)
            try:
                connection.execute(
                    "UPDATE OR IGNORE incident_identities SET incident_id = ? WHERE incident_id = ?",
                    (canonical_id, mid),
                )
                connection.execute("DELETE FROM incident_identities WHERE incident_id = ?", (mid,))
            except sqlite3.OperationalError:
                pass

            # incident_semantic_vectors (if exists)
            try:
                connection.execute("DELETE FROM incident_semantic_vectors WHERE incident_id = ?", (mid,))
            except sqlite3.OperationalError:
                pass

            # Record redirect so stale candidate links and detail lookups follow the merge
            try:
                connection.execute(
                    "UPDATE incident_redirects SET target_id = ? WHERE target_id = ?",
                    (canonical_id, mid),
                )
                connection.execute(
                    "INSERT OR REPLACE INTO incident_redirects(source_id, target_id) VALUES (?, ?)",
                    (mid, canonical_id),
                )
            except sqlite3.OperationalError:
                pass

            # Delete merged incident record
            connection.execute("DELETE FROM incidents WHERE incident_id = ?", (mid,))

        # 7. Record a manual merge audit revision
        rev_id = f"rev-merge-{uuid.uuid4().hex[:8]}"
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        connection.execute(
            """
            INSERT INTO incident_revisions(revision_id, incident_id, observed_at, material_facts_json, source_message_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (rev_id, canonical_id, now_iso, json.dumps(combined_facts), 0),
        )

        # 7. Record in observation_reviews if table exists
        try:
            connection.execute(
                """
                INSERT OR IGNORE INTO observation_reviews(message_id, action, reason, actor, created_at, version)
                VALUES (?, 'promote', 'manual_promotion', 'local', ?, 'promote-1')
                """,
                (mid, now_iso),
            )
        except sqlite3.OperationalError:
            pass

        if _connection is None:
            connection.execute("COMMIT")

        return {
            "status": "success",
            "action": "merge",
            "canonical_id": canonical_id,
            "merged_ids": unique_merge_ids,
            "first_seen_at": merged_first_seen,
            "last_seen_at": merged_last_seen,
            "identity_count": len(combined_identities),
            "fact_count": len(combined_facts),
        }
    except Exception:
        try:
            connection.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        if _connection is None:
            connection.close()


def split_incident(
    db_path: Path,
    incident_id: str,
    observation_ids: list[int],
    new_incident_id: str | None = None,
    *, _connection: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Split specified observations from an incident into a new distinct incident.

    Validates that some observations remain in the original incident,
    creates the new incident, repoints child tables for the split observations,
    and updates timebounds/facts for both incidents.
    """
    if not incident_id:
        raise ValueError("incident_id is required")
    if not observation_ids:
        raise ValueError("observation_ids cannot be empty")

    split_msg_ids = list(dict.fromkeys(observation_ids))
    target_new_id = new_incident_id.strip() if new_incident_id else f"inc-split-{uuid.uuid4().hex[:8]}"

    connection = _connection or sqlite3.connect(db_path, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        if _connection is None:
            connection.execute("BEGIN IMMEDIATE")

        # 1. Fetch original incident
        orig_row = connection.execute(
            "SELECT incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json "
            "FROM incidents WHERE incident_id = ?",
            (incident_id,),
        ).fetchone()
        if not orig_row:
            raise StateError(f"incident {incident_id!r} not found")

        # 2. Check total observations belonging to incident
        obs_rows = connection.execute(
            "SELECT message_id, features_json, audit_json FROM observations WHERE incident_id = ?",
            (incident_id,),
        ).fetchall()
        all_msg_ids = {r[0] for r in obs_rows}
        for mid in split_msg_ids:
            if mid not in all_msg_ids:
                raise StateError(f"observation {mid} does not belong to incident {incident_id!r}")

        remaining_msg_ids = all_msg_ids - set(split_msg_ids)
        if not remaining_msg_ids:
            raise ValueError("cannot split all observations away; use incident delete or merge instead")

        # 3. Partition features & facts for split observations vs remaining
        split_facts: list[dict[str, Any]] = []
        split_fact_keys: set[str] = set()
        split_identities: list[str] = []

        remaining_facts: list[dict[str, Any]] = []
        remaining_fact_keys: set[str] = set()
        remaining_identities: list[str] = []

        for mid, f_json, _ in obs_rows:
            target_facts = split_facts if mid in split_msg_ids else remaining_facts
            target_keys = split_fact_keys if mid in split_msg_ids else remaining_fact_keys
            target_idents = split_identities if mid in split_msg_ids else remaining_identities
            try:
                features = json.loads(f_json) if f_json else {}
                for k in (*features.get("identifiers", []), *features.get("actors", []), *features.get("malware", [])):
                    if k and k not in target_idents:
                        target_idents.append(k)
                for f in features.get("facts", []):
                    if isinstance(f, dict):
                        fkey = f"{f.get('type')}:{f.get('value')}"
                        if fkey not in target_keys:
                            target_keys.add(fkey)
                            target_facts.append(f)
            except Exception:
                pass

        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        orig_first = orig_row[1]
        orig_last = orig_row[2]

        # 4. Create new incident
        connection.execute(
            """
            INSERT INTO incidents(incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                target_new_id,
                orig_first,
                orig_last,
                json.dumps(split_identities),
                json.dumps(split_facts),
            ),
        )

        # 5. Repoint observations
        split_ph = ",".join("?" for _ in split_msg_ids)
        q_obs = f"UPDATE observations SET incident_id = ? WHERE message_id IN ({split_ph})"  # nosec B608
        connection.execute(q_obs, (target_new_id, *split_msg_ids))

        # 6. Repoint incident_sources
        q_src = f"UPDATE incident_sources SET incident_id = ? WHERE message_id IN ({split_ph})"  # nosec B608
        connection.execute(q_src, (target_new_id, *split_msg_ids))

        # 7. Repoint observation_rule_decisions
        q_dec = f"UPDATE observation_rule_decisions SET incident_id = ? WHERE message_id IN ({split_ph})"  # nosec B608
        connection.execute(q_dec, (target_new_id, *split_msg_ids))

        # 8. Repoint revisions originating from split messages
        q_rev = f"UPDATE incident_revisions SET incident_id = ? WHERE source_message_id IN ({split_ph})"  # nosec B608
        connection.execute(q_rev, (target_new_id, *split_msg_ids))

        # 9. Update remaining incident facts & identities
        connection.execute(
            """
            UPDATE incidents
            SET identity_json = ?, current_facts_json = ?
            WHERE incident_id = ?
            """,
            (
                json.dumps(remaining_identities or json.loads(orig_row[3])),
                json.dumps(remaining_facts or json.loads(orig_row[4])),
                incident_id,
            ),
        )

        # Record split revision for new incident
        rev_id = f"rev-split-{uuid.uuid4().hex[:8]}"
        connection.execute(
            """
            INSERT INTO incident_revisions(revision_id, incident_id, observed_at, material_facts_json, source_message_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (rev_id, target_new_id, now_iso, json.dumps(split_facts), split_msg_ids[0]),
        )

        # Maintain incident_identities if table exists
        try:
            for k in split_identities:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO incident_identities(incident_id, identity_key, rule_id, first_seen_at, last_seen_at)
                    VALUES (?, ?, '', ?, ?)
                    """,
                    (target_new_id, k, orig_first, orig_last),
                )
        except sqlite3.OperationalError:
            pass

        if _connection is None:
            connection.execute("COMMIT")

        return {
            "status": "success",
            "action": "split",
            "original_incident_id": incident_id,
            "new_incident_id": target_new_id,
            "split_observation_ids": split_msg_ids,
            "remaining_observation_count": len(remaining_msg_ids),
        }
    except Exception:
        try:
            connection.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        if _connection is None:
            connection.close()


def load_raw_message_texts(
    connection: sqlite3.Connection, message_ids: list[int]
) -> dict[int, str]:
    """Fetch stored raw message text keyed by message_id (safe on legacy schemas)."""
    unique_ids = list(dict.fromkeys(int(mid) for mid in message_ids if mid is not None))
    if not unique_ids:
        return {}
    placeholders = ",".join("?" for _ in unique_ids)
    try:
        rows = connection.execute(
            f"SELECT message_id, raw_text FROM raw_messages WHERE message_id IN ({placeholders})",  # nosec B608
            unique_ids,
        ).fetchall()
    except sqlite3.OperationalError:
        return {}
    return {int(r[0]): str(r[1]) for r in rows if r[1] is not None}


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_EVENT_TYPE_PRIORITY = {
    "initial": 0,
    "update": 1,
    "confirmation": 2,
    "observation": 3,
    "duplicate": 4,
    "alert_sent": 5,
    "operation": 6,
}
_OPERATION_TITLES = {
    "merge": "Gộp sự cố thủ công",
    "split": "Tách sự cố thủ công",
    "assign": "Gán tin vào sự cố",
    "dismiss": "Bỏ qua tin rà soát",
    "reopen": "Mở lại sự cố",
}


def _plain_alert_text(content_html: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", content_html or "", flags=re.IGNORECASE)
    text = _HTML_TAG_RE.sub("", text)
    text = unescape(text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _json_contains_exact_value(raw_json: str | None, target: str) -> bool:
    if not raw_json or target not in raw_json:
        return False
    try:
        parsed = json.loads(raw_json)
    except (ValueError, TypeError):
        return False

    stack: list[Any] = [parsed]
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            if node == target:
                return True
        elif isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return False


def _table_exists(connection: sqlite3.Connection, table_name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def get_incident_detail(db_path: Path, incident_id: str) -> dict[str, Any] | None:
    """Fetch full incident detail including observations, sources, revisions, and recording history."""
    connection = sqlite3.connect(db_path)
    try:
        row = connection.execute(
            "SELECT incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json "
            "FROM incidents WHERE incident_id = ?",
            (incident_id,),
        ).fetchone()
        if not row:
            return None

        # Observations
        obs_rows = connection.execute(
            """
            SELECT message_id, decision, audit_json, features_json
            FROM observations
            WHERE incident_id = ?
            ORDER BY message_id ASC
            """,
            (incident_id,),
        ).fetchall()
        raw_texts = load_raw_message_texts(connection, [r[0] for r in obs_rows])
        observations = []
        for r in obs_rows:
            audit = json.loads(r[2]) if r[2] else {}
            features = json.loads(r[3]) if r[3] else {}
            observations.append({
                "message_id": r[0],
                "decision": r[1],
                "canonical_url": audit.get("canonical_url"),
                "canonical_summary": audit.get("canonical_summary"),
                "raw_text": raw_texts.get(r[0]),
                "features": features,
                "reason_codes": audit.get("reason_codes", []),
                "candidate_ids": audit.get("candidate_ids", []),
                "identity_confidence": audit.get("identity_confidence"),
                "material_fact_types": audit.get("material_fact_types", []),
                "matched_rule_ids": features.get("matched_rule_ids", []),
                "event_time": features.get("event_time"),
                "published_at": audit.get("published_at"),
                "ingested_at": audit.get("ingested_at"),
                "identity_shadow": audit.get("identity_shadow", {}),
            })

        # Revisions
        rev_rows = connection.execute(
            """
            SELECT revision_id, observed_at, material_facts_json, source_message_id
            FROM incident_revisions
            WHERE incident_id = ?
            ORDER BY observed_at ASC
            """,
            (incident_id,),
        ).fetchall()
        revisions = []
        for r in rev_rows:
            revisions.append({
                "revision_id": r[0],
                "observed_at": r[1],
                "material_facts": json.loads(r[2]) if r[2] else [],
                "source_message_id": r[3],
            })

        # Sources
        src_rows = connection.execute(
            """
            SELECT message_id, canonical_url, source_role
            FROM incident_sources
            WHERE incident_id = ?
            ORDER BY message_id ASC
            """,
            (incident_id,),
        ).fetchall()
        sources = [
            {"message_id": r[0], "canonical_url": r[1], "source_role": r[2]}
            for r in src_rows
        ]
        source_roles = {s["message_id"]: s["source_role"] for s in sources}

        # Telegram outbound alerts
        sent_alerts: list[dict[str, Any]] = []
        if _table_exists(connection, "telegram_sent_messages"):
            try:
                alert_rows = connection.execute(
                    """
                    SELECT id, telegram_message_id, reply_to_message_id, message_kind, title, content_html, status, sent_at
                    FROM telegram_sent_messages
                    WHERE incident_id = ?
                    ORDER BY sent_at ASC, id ASC
                    """,
                    (incident_id,),
                ).fetchall()
                for ar in alert_rows:
                    plain = _plain_alert_text(str(ar[5] or ""))
                    sent_alerts.append({
                        "id": ar[0],
                        "telegram_message_id": ar[1],
                        "reply_to_message_id": ar[2],
                        "message_kind": ar[3],
                        "title": ar[4],
                        "content_html": ar[5],
                        "plain_text": plain,
                        "status": ar[6],
                        "sent_at": ar[7],
                    })
            except sqlite3.OperationalError:
                sent_alerts = []

        # Manual operations (exact incident_id match in JSON arguments/snapshots)
        operations: list[dict[str, Any]] = []
        if _table_exists(connection, "incident_operations"):
            try:
                op_rows = connection.execute(
                    """
                    SELECT operation_id, kind, args_json, reason, actor, created_at, before_json, after_json, undone_at
                    FROM incident_operations
                    ORDER BY created_at ASC
                    """
                ).fetchall()
                for opr in op_rows:
                    if any(
                        _json_contains_exact_value(blob, incident_id)
                        for blob in (opr[2], opr[6], opr[7])
                    ):
                        operations.append({
                            "operation_id": opr[0],
                            "kind": opr[1],
                            "args": json.loads(opr[2]) if opr[2] else {},
                            "reason": opr[3],
                            "actor": opr[4],
                            "created_at": opr[5],
                            "undone_at": opr[8],
                        })
            except sqlite3.OperationalError:
                operations = []

        from mbi.domain.incident_quality import fact_history
        current_facts = json.loads(row[4]) if row[4] else []
        try:
            history = fact_history(current_facts)
        except ValueError:
            history = [{**fact, "status": "unresolved_reference"} for fact in current_facts]

        rev_by_msg = {rev["source_message_id"]: rev for rev in revisions}
        revision_fact_sigs = {
            (str(f.get("type", "")).strip().lower(), " ".join(str(f.get("value", "")).split()))
            for rev in revisions
            for f in (rev.get("material_facts") or [])
            if isinstance(f, dict)
        }
        initial_fallback_facts = [
            f for f in current_facts
            if isinstance(f, dict)
            and (str(f.get("type", "")).strip().lower(), " ".join(str(f.get("value", "")).split()))
            not in revision_fact_sigs
        ]

        history_entries: list[dict[str, Any]] = []
        seen_revision_ids: set[str] = set()

        for obs in observations:
            msg_id = obs["message_id"]
            rev = rev_by_msg.get(msg_id)
            if rev:
                seen_revision_ids.add(rev["revision_id"])
            decision = str(obs.get("decision") or "")
            if decision == "new_incident":
                event_type, title = "initial", "Ghi nhận ban đầu"
            elif decision == "material_update" or (rev and rev.get("material_facts")):
                event_type, title = "update", "Cập nhật thông tin mới"
            elif decision == "authoritative_no_delta":
                event_type, title = "confirmation", "Xác nhận từ nguồn chính thống"
            elif decision == "duplicate":
                event_type, title = "duplicate", "Tin trùng lặp (không thêm mới)"
            else:
                event_type, title = "observation", "Ghi nhận tin nguồn"

            added_facts: list[dict[str, Any]] = []
            if rev and rev.get("material_facts"):
                added_facts = list(rev["material_facts"])
            elif event_type == "initial":
                feat_facts = obs.get("features", {}).get("facts")
                if isinstance(feat_facts, list) and feat_facts:
                    added_facts = list(feat_facts)
                else:
                    added_facts = list(initial_fallback_facts)

            timestamp = (
                (rev.get("observed_at") if rev else None)
                or obs.get("published_at")
                or obs.get("ingested_at")
                or row[1]
            )
            summary = obs.get("canonical_summary") or obs.get("features", {}).get("summary")
            history_entries.append({
                "id": f"obs-{msg_id}",
                "timestamp": timestamp,
                "event_type": event_type,
                "title": title,
                "summary": summary,
                "message_id": msg_id,
                "source_url": obs.get("canonical_url"),
                "source_role": source_roles.get(msg_id),
                "matched_rule_ids": obs.get("matched_rule_ids", []),
                "decision": decision,
                "added_facts": added_facts,
                "raw_text": obs.get("raw_text"),
                "revision_id": rev["revision_id"] if rev else None,
            })

        for rev in revisions:
            if rev["revision_id"] in seen_revision_ids:
                continue
            history_entries.append({
                "id": f"rev-{rev['revision_id']}",
                "timestamp": rev.get("observed_at") or row[2],
                "event_type": "update",
                "title": "Bổ sung dữ kiện sự cố",
                "summary": None,
                "message_id": rev.get("source_message_id"),
                "source_url": None,
                "source_role": source_roles.get(rev.get("source_message_id")),
                "matched_rule_ids": [],
                "decision": None,
                "added_facts": rev.get("material_facts", []),
                "raw_text": None,
                "revision_id": rev["revision_id"],
            })

        for alert in sent_alerts:
            kind = str(alert.get("message_kind") or "")
            history_entries.append({
                "id": f"tg-{alert['id']}",
                "timestamp": alert.get("sent_at"),
                "event_type": "alert_sent",
                "title": (
                    "Đã gửi cảnh báo Telegram"
                    if kind == "realtime_new"
                    else "Đã gửi cập nhật Telegram"
                ),
                "summary": alert.get("plain_text") or alert.get("title"),
                "telegram_message_id": alert.get("telegram_message_id"),
                "reply_to_message_id": alert.get("reply_to_message_id"),
                "status": alert.get("status"),
                "added_facts": [],
            })

        for op in operations:
            kind = str(op.get("kind") or "")
            history_entries.append({
                "id": f"op-{op['operation_id']}",
                "timestamp": op.get("created_at"),
                "event_type": "operation",
                "title": _OPERATION_TITLES.get(kind, f"Thao tác {kind}"),
                "summary": op.get("reason"),
                "actor": op.get("actor"),
                "undone_at": op.get("undone_at"),
                "added_facts": [],
            })

        history_entries.sort(
            key=lambda entry: (
                str(entry.get("timestamp") or ""),
                _EVENT_TYPE_PRIORITY.get(str(entry.get("event_type") or ""), 99),
                str(entry.get("id") or ""),
            )
        )

        return {
            "incident_id": row[0],
            "first_seen_at": row[1],
            "last_seen_at": row[2],
            "identity_keys": json.loads(row[3]) if row[3] else [],
            "current_facts": current_facts,
            "fact_history": history,
            "observations": observations,
            "revisions": revisions,
            "sources": sources,
            "sent_alerts": sent_alerts,
            "operations": operations,
            "history_entries": history_entries,
            "timeline": [
                {"kind": "observation", "message_id": item["message_id"],
                 "event_time": item["event_time"], "published_at": item["published_at"],
                 "ingested_at": item["ingested_at"], "decision": item["decision"]}
                for item in observations
            ] + [{"kind": "revision", **item} for item in revisions],
        }
    finally:
        connection.close()


def _load_generic_malware_terms() -> set[str]:
    terms = {
        "malware", "mã độc", "phần mềm độc hại", "ransomware", "trojan",
        "infostealer", "stealer", "loader", "dropper", "botnet", "phishing",
        "virus", "spyware", "backdoor", "rootkit", "wiper", "rat", "worm",
        "c2", "c&c",
    }
    try:
        import tomllib
        rules_path = Path("config/profiles/mti/rules.toml")
        if rules_path.is_file():
            with open(rules_path, "rb") as f:
                data = tomllib.load(f)
                catalog = data.get("rules", {}).get("catalogs", {}).get("generic_malware_terms", [])
                if catalog:
                    return {str(m).strip().lower() for m in catalog if str(m).strip()}
    except Exception:
        pass
    return terms


def scan_uncertain_observations(
    db_path: Path,
    *,
    hours: int = 72,
    limit: int = 20,
    min_confidence: float = 0.85,
) -> list[dict[str, Any]]:
    """Scan unassigned/uncertain observations for high-potential incidents."""
    if not db_path.exists():
        return []

    cutoff = ""
    if hours > 0:
        cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA busy_timeout = 5000")
        has_reviews = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observation_reviews'"
        ).fetchone() is not None

        if has_reviews:
            query = """
            SELECT message_id, features_json, audit_json
            FROM observations
            WHERE decision = 'uncertain' AND incident_id IS NULL
              AND NOT EXISTS (SELECT 1 FROM observation_reviews r WHERE r.message_id = observations.message_id)
            ORDER BY message_id DESC
            """
        else:
            query = """
            SELECT message_id, features_json, audit_json
            FROM observations
            WHERE decision = 'uncertain' AND incident_id IS NULL
            ORDER BY message_id DESC
            """
        rows = conn.execute(query).fetchall()
    finally:
        conn.close()

    candidates: list[dict[str, Any]] = []
    for mid, feat_str, audit_str in rows:
        feat = json.loads(feat_str) if feat_str else {}
        audit = json.loads(audit_str) if audit_str else {}

        pub_at = audit.get("published_at") or feat.get("event_time") or audit.get("ingested_at") or ""
        if cutoff and pub_at and pub_at < cutoff:
            continue

        confidence = feat.get("confidence", 0.0)
        identifiers = feat.get("identifiers", []) or []
        vendors = feat.get("vendors_products", []) or []
        malware = feat.get("malware", []) or []
        facts = feat.get("facts", []) or []
        impact = feat.get("impact", []) or []
        typed_idents = audit.get("identity_shadow", {}).get("typed_identities", []) or []

        shadow_idents = [ti.get("value") for ti in typed_idents if ti.get("value")]
        all_idents = list(dict.fromkeys(identifiers + shadow_idents))
        all_products = list(dict.fromkeys(vendors + [ti.get("value") for ti in typed_idents if ti.get("type") == "product"]))

        if not all_idents and not all_products and not malware:
            continue

        tier = "MEDIUM"
        reasons = []
        has_cve_or_ghsa = any(str(i).upper().startswith(("CVE-", "GHSA-")) for i in all_idents)
        matched_rules = feat.get("matched_rule_ids", []) or []
        generic_malware = _load_generic_malware_terms()
        specific_malware = [m for m in malware if str(m).strip().lower() not in generic_malware]

        if has_cve_or_ghsa:
            tier = "HIGH"
            reasons.append("Contains explicit CVE/GHSA identifier")
        elif matched_rules:
            tier = "HIGH"
            reasons.append(f"Matched security rules: {', '.join(matched_rules[:2])}")
        elif specific_malware and (all_products or feat.get("actors")):
            tier = "HIGH"
            reasons.append(f"Specific malware family: {', '.join(specific_malware[:2])}")

        if all_products:
            reasons.append(f"Products: {', '.join(all_products[:2])}")
        if confidence >= min_confidence:
            reasons.append(f"High confidence ({confidence})")

        fact_preview = "; ".join(f.get("value", "") for f in facts if isinstance(f, dict))[:140]

        candidates.append({
            "message_id": mid,
            "tier": tier,
            "confidence": confidence,
            "identifiers": all_idents[:4],
            "products": all_products[:3],
            "malware": malware[:2],
            "reasons": reasons,
            "published_at": pub_at,
            "summary": fact_preview or (impact[0] if impact else "No summary"),
            "canonical_url": audit.get("canonical_url"),
            "promote_command": f"uv run python scripts/agent_ops.py promote --message-id {mid} --execute",
        })

        if len(candidates) >= limit:
            break

    candidates.sort(key=lambda x: (0 if x["tier"] == "HIGH" else 1, -x["message_id"]))
    return candidates


def promote_observation(
    db_path: Path,
    message_id: int,
    custom_incident_id: str | None = None,
    *,
    _connection: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Promote an unassigned or uncertain observation into a standalone verified incident."""
    if not message_id or message_id <= 0:
        raise ValueError("Valid message_id is required")

    connection = _connection or sqlite3.connect(db_path, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        if _connection is None:
            connection.execute("BEGIN IMMEDIATE")

        obs_row = connection.execute(
            "SELECT message_id, incident_id, features_json, decision, audit_json FROM observations WHERE message_id = ?",
            (message_id,),
        ).fetchone()
        if not obs_row:
            raise ValueError(f"Observation {message_id} not found")

        mid, existing_inc_id, feat_str, decision, audit_str = obs_row
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        if existing_inc_id:
            # Already an incident; confirming it completes operator review for multiple_candidates
            try:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO observation_reviews(message_id, action, reason, actor, created_at, version)
                    VALUES (?, 'confirm', 'confirmed_standalone_incident', 'operator', ?, 'v1')
                    """,
                    (mid, now_iso),
                )
            except sqlite3.OperationalError:
                pass
            if _connection is None:
                connection.execute("COMMIT")
            return {
                "status": "success",
                "action": "confirmed",
                "incident_id": existing_inc_id,
                "message_id": mid,
            }

        features = json.loads(feat_str) if feat_str else {}
        audit = json.loads(audit_str) if audit_str else {}

        target_inc_id = custom_incident_id or f"inc-{str(mid).zfill(6)}"
        if connection.execute("SELECT 1 FROM incidents WHERE incident_id = ?", (target_inc_id,)).fetchone():
            target_inc_id = f"inc-{str(mid).zfill(6)}-promoted"

        event_time = (
            features.get("event_time")
            or audit.get("published_at")
            or audit.get("event_time")
            or datetime.now(UTC).isoformat().replace("+00:00", "Z")
        )

        idents: list[str] = []
        seen_lower: set[str] = set()
        raw_candidates = (
            features.get("identifiers", [])
            + features.get("vendors_products", [])
            + [ti.get("value") for ti in audit.get("identity_shadow", {}).get("typed_identities", []) if isinstance(ti, dict)]
        )
        for raw in raw_candidates:
            if raw and str(raw).strip():
                norm = str(raw).strip()
                if norm.lower() not in seen_lower:
                    seen_lower.add(norm.lower())
                    idents.append(norm)
        if not idents:
            idents = [f"Observation-{mid}"]

        facts = features.get("facts") or []
        canonical_url = audit.get("canonical_url") or f"https://t.me/c/1640733377/{mid}"

        # 1. Insert into incidents
        connection.execute(
            """
            INSERT INTO incidents(incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (target_inc_id, event_time, event_time, json.dumps(idents, ensure_ascii=False), json.dumps(facts, ensure_ascii=False)),
        )

        # 2. Insert into incident_sources
        connection.execute(
            """
            INSERT OR IGNORE INTO incident_sources(incident_id, message_id, canonical_url, source_role)
            VALUES (?, ?, ?, ?)
            """,
            (target_inc_id, mid, canonical_url, "news"),
        )

        # 3. Insert into incident_identities
        try:
            for ident in idents:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO incident_identities(incident_id, identity_key, rule_id, first_seen_at, last_seen_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (target_inc_id, ident, "manual_promotion", event_time, event_time),
                )
        except sqlite3.OperationalError:
            pass

        # 4. Insert revision
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        rev_id = f"rev-promote-{mid}"
        connection.execute(
            """
            INSERT INTO incident_revisions(revision_id, incident_id, observed_at, material_facts_json, source_message_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (rev_id, target_inc_id, now_iso, json.dumps(facts, ensure_ascii=False), mid),
        )

        # 5. Update observation
        audit["decision_kind"] = "new_incident"
        if "reason_codes" in audit:
            audit["reason_codes"] = ["manual_promotion"]
        connection.execute(
            """
            UPDATE observations
            SET incident_id = ?, decision = 'new_incident', audit_json = ?
            WHERE message_id = ?
            """,
            (target_inc_id, json.dumps(audit, ensure_ascii=False), mid),
        )

        # 6. Update observation_rule_decisions if exists
        try:
            connection.execute(
                """
                UPDATE observation_rule_decisions
                SET incident_id = ?, decision_kind = 'new_incident'
                WHERE message_id = ?
                """,
                (target_inc_id, mid),
            )
        except sqlite3.OperationalError:
            pass

        # 7. Record in observation_reviews
        try:
            connection.execute(
                """
                INSERT OR IGNORE INTO observation_reviews(message_id, action, reason, actor, created_at, version)
                VALUES (?, 'create', 'promoted_to_incident', 'operator', ?, 'v1')
                """,
                (mid, now_iso),
            )
        except sqlite3.OperationalError:
            pass

        if _connection is None:
            connection.execute("COMMIT")

        return {
            "status": "success",
            "action": "promote_executed",
            "incident_id": target_inc_id,
            "message_id": mid,
            "identities": idents,
            "facts_count": len(facts),
        }
    except Exception:
        if _connection is None:
            try:
                connection.execute("ROLLBACK")
            except sqlite3.OperationalError:
                pass
        raise
    finally:
        if _connection is None:
            connection.close()



def auto_promote_high_tier_observations(
    db_path: Path,
    *,
    hours: int = 72,
    min_confidence: float = 0.80,
    limit: int = 50,
) -> dict[str, Any]:
    """Auto-promote high-tier uncertain observations and confirm flagged high-tier review items."""
    from mbi.adapters.state.incident_workflow import list_review_queue

    # 1. High-tier candidates from uncertain radar (orphans)
    candidates = scan_uncertain_observations(db_path, hours=hours, limit=limit, min_confidence=min_confidence)
    high_tier_candidates = [
        c for c in candidates if c.get("tier") == "HIGH" and c.get("confidence", 0) >= min_confidence
    ]
    target_ids = {c["message_id"]: c for c in high_tier_candidates}

    # 2. Also include HIGH tier items waiting in the review queue (e.g. multiple_candidates)
    queue = list_review_queue(db_path, tier="HIGH", hours=hours, limit=limit)
    for q_item in queue.get("items", []):
        mid = q_item["message_id"]
        if mid not in target_ids:
            target_ids[mid] = {
                "message_id": mid,
                "tier": "HIGH",
                "summary": q_item.get("summary", ""),
                "reasons": q_item.get("reasons", []),
            }

    promoted: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for mid, item in target_ids.items():
        try:
            res = promote_observation(db_path, mid)
            promoted.append({
                "message_id": mid,
                "incident_id": res["incident_id"],
                "action": res.get("action", "promoted"),
                "reasons": item.get("reasons", []),
                "summary": item.get("summary", ""),
            })
        except Exception as exc:
            errors.append({"message_id": mid, "error": str(exc)})

    return {
        "status": "success",
        "total_high_tier_scanned": len(target_ids),
        "promoted_count": len(promoted),
        "promoted": promoted,
        "errors": errors,
    }


def dismiss_legacy_observations(
    db_path: Path,
    *,
    older_than_hours: int = 72,
    reason: str = "auto_legacy_dismiss",
    limit: int = 5000,
) -> dict[str, Any]:
    """Safely archive pending observations older than cutoff hours into observation_reviews."""
    if not db_path.exists():
        return {"status": "error", "message": "Database not found"}

    cutoff = (datetime.now(UTC) - timedelta(hours=older_than_hours)).isoformat().replace("+00:00", "Z")
    conn = sqlite3.connect(db_path)
    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    dismissed_count = 0
    try:
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("BEGIN IMMEDIATE")

        rows = conn.execute(
            """
            SELECT o.message_id
            FROM observations o
            WHERE NOT EXISTS (SELECT 1 FROM observation_reviews r WHERE r.message_id = o.message_id)
              AND COALESCE(o.decision, '') != 'excluded'
              AND (
                json_extract(o.audit_json, '$.published_at') < ?
                OR (json_extract(o.audit_json, '$.published_at') IS NULL AND o.message_id < (
                    SELECT COALESCE(MAX(message_id) - 100, 0) FROM observations
                ))
              )
            LIMIT ?
            """,
            (cutoff, limit),
        ).fetchall()

        for (mid,) in rows:
            conn.execute(
                """
                INSERT INTO observation_reviews(message_id, action, reason, actor, created_at, version)
                VALUES(?, 'ignore', ?, 'automation', ?, 'v1')
                """,
                (mid, reason, now_iso),
            )
            dismissed_count += 1

        conn.commit()
    except Exception as exc:
        conn.rollback()
        raise exc
    finally:
        conn.close()

    return {
        "status": "success",
        "dismissed_count": dismissed_count,
        "cutoff": cutoff,
    }


def rotate_safety_backups(backup_dir: Path, *, keep_latest: int | None = None) -> list[Path]:
    """Keep only the newest N safety backups in backup_dir and delete older ones."""
    if not backup_dir.is_dir():
        return []
    if keep_latest is None:
        raw_keep = os.environ.get("MBI_BACKUP_RETENTION_COUNT", "7").strip()
        try:
            keep_latest = max(1, int(raw_keep))
        except ValueError:
            keep_latest = 7
    candidates = sorted(
        (p for p in backup_dir.iterdir() if p.is_file() and ".bak_" in p.name),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed: list[Path] = []
    for stale in candidates[keep_latest:]:
        try:
            stale.unlink()
            removed.append(stale)
        except OSError:
            pass
    return removed


def create_safety_backup(
    db_path: Path,
    tag: str = "ops",
    *,
    compress: bool = True,
    keep_latest: int | None = None,
) -> Path:
    """Create a timestamped (gzip-compressed by default) safety backup and rotate old backups."""
    import gzip
    import shutil

    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    raw_backup_path = backup_dir / f"{db_path.name}.bak_{tag}_{timestamp}"

    src_conn = sqlite3.connect(db_path)
    dst_conn = sqlite3.connect(raw_backup_path)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    final_path = raw_backup_path
    if compress:
        gz_path = Path(f"{raw_backup_path}.gz")
        with raw_backup_path.open("rb") as f_in, gzip.open(gz_path, "wb", compresslevel=6) as f_out:
            shutil.copyfileobj(f_in, f_out, length=1024 * 256)
        raw_backup_path.unlink(missing_ok=True)
        final_path = gz_path

    rotate_safety_backups(backup_dir, keep_latest=keep_latest)
    return final_path


def _build_incident_indexes(
    cur: sqlite3.Cursor,
) -> tuple[
    dict[str, set[str]],
    dict[str, set[str]],
    dict[str, set[str]],
    dict[str, set[str]],
    dict[str, dict[str, Any]],
]:
    ident_to_inc: dict[str, set[str]] = defaultdict(set)
    product_to_inc: dict[str, set[str]] = defaultdict(set)
    malware_to_inc: dict[str, set[str]] = defaultdict(set)
    actor_to_inc: dict[str, set[str]] = defaultdict(set)
    inc_info: dict[str, dict[str, Any]] = {}

    for row in cur.execute(
        "SELECT incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json FROM incidents"
    ).fetchall():
        if isinstance(row, sqlite3.Row) or isinstance(row, dict):
            inc_id = row["incident_id"]
            ident_raw = row["identity_json"]
            facts_raw = row["current_facts_json"]
            first_seen = row["first_seen_at"]
            last_seen = row["last_seen_at"]
        else:
            inc_id, first_seen, last_seen, ident_raw, facts_raw = row[0], row[1], row[2], row[3], row[4]

        ident = json.loads(ident_raw) if ident_raw else []
        facts = json.loads(facts_raw) if facts_raw else []
        inc_info[inc_id] = {
            "first_seen_at": first_seen,
            "last_seen_at": last_seen,
            "ident": ident,
            "facts": facts,
        }
        for ik in ident:
            ik_str = str(ik).strip()
            if re.match(r"^(CVE-\d{4}-\d+|GHSA-[a-z0-9\-]+)", ik_str, re.IGNORECASE):
                ident_to_inc[ik_str.upper()].add(inc_id)
            elif ";" in ik_str:
                product_to_inc[ik_str.lower()].add(inc_id)
            else:
                actor_to_inc[ik_str.lower()].add(inc_id)

        for f in facts:
            ftype = str(f.get("type", "")).lower()
            val = str(f.get("value", "")).strip()
            for cve_match in re.findall(
                r"CVE-\d{4}-\d+|GHSA-[a-zA-Z0-9\-]+", val, re.IGNORECASE
            ):
                ident_to_inc[cve_match.upper()].add(inc_id)
            if "product" in ftype and ";" in val:
                product_to_inc[val.lower()].add(inc_id)
            elif "malware" in ftype and len(val) >= 3:
                malware_to_inc[val.lower()].add(inc_id)
            elif "actor" in ftype and len(val) >= 3:
                actor_to_inc[val.lower()].add(inc_id)

    return ident_to_inc, product_to_inc, malware_to_inc, actor_to_inc, inc_info


def _match_by_cve(
    msg_id: int,
    feat: dict[str, Any],
    audit: dict[str, Any],
    ident_to_inc: dict[str, set[str]],
) -> dict[str, Any] | None:
    identifiers = feat.get("identifiers", [])
    facts = feat.get("facts", [])
    event_time = feat.get("event_time") or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    canonical_url = audit.get("canonical_url") or f"https://t.me/c/1640733377/{msg_id}"

    found_cves = set()
    for id_val in identifiers:
        found_cves.add(str(id_val).strip().upper())
    for f in facts:
        for ev in f.get("evidence", []):
            for cve in re.findall(r"CVE-\d{4}-\d+|GHSA-[a-zA-Z0-9\-]+", str(ev), re.IGNORECASE):
                found_cves.add(cve.upper())

    cve_target_incs: dict[str, list[str]] = defaultdict(list)
    for cve in found_cves:
        if cve in ident_to_inc:
            for inc in ident_to_inc[cve]:
                cve_target_incs[inc].append(cve)

    if not cve_target_incs:
        return None

    sorted_incs = sorted(cve_target_incs.items(), key=lambda x: len(x[1]), reverse=True)
    best_inc, matched_ids = sorted_incs[0]
    return {
        "message_id": msg_id,
        "target_incident": best_inc,
        "reason": f"CVE: {', '.join(matched_ids)}",
        "facts": facts,
        "event_time": event_time,
        "canonical_url": canonical_url,
        "audit": audit,
    }


def _match_by_entities(
    msg_id: int,
    feat: dict[str, Any],
    audit: dict[str, Any],
    product_to_inc: dict[str, set[str]],
    malware_to_inc: dict[str, set[str]],
    actor_to_inc: dict[str, set[str]],
) -> dict[str, Any] | None:
    products = feat.get("vendors_products", [])
    actors = feat.get("actors", [])
    malware = feat.get("malware", [])
    facts = feat.get("facts", [])
    event_time = feat.get("event_time") or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    canonical_url = audit.get("canonical_url") or f"https://t.me/c/1640733377/{msg_id}"

    matched_other: dict[str, list[str]] = defaultdict(list)
    for mal in malware:
        m_low = mal.strip().lower()
        if m_low in malware_to_inc:
            for inc in malware_to_inc[m_low]:
                matched_other[inc].append(f"Malware:{mal}")
    for act in actors:
        a_low = act.strip().lower()
        if a_low in actor_to_inc and len(a_low) >= 4 and a_low not in ("unknown", "dprk", "china", "russia"):
            for inc in actor_to_inc[a_low]:
                matched_other[inc].append(f"Actor:{act}")
    for prod in products:
        p_low = prod.strip().lower()
        if p_low in product_to_inc and not any(gen in p_low for gen in ["linux;", "windows;", "cloud;", "wordpress;"]):
            for inc in product_to_inc[p_low]:
                matched_other[inc].append(f"Product:{prod}")

    for inc_id, reasons in matched_other.items():
        has_act = any("Actor" in r for r in reasons)
        has_mal = any("Malware" in r for r in reasons)
        has_prod = any("Product" in r for r in reasons)
        if (has_act and has_mal) or (has_act and has_prod) or (has_mal and has_prod):
            return {
                "message_id": msg_id,
                "target_incident": inc_id,
                "reason": f"Entity: {', '.join(reasons)}",
                "facts": facts,
                "event_time": event_time,
                "canonical_url": canonical_url,
                "audit": audit,
            }
    return None


def _match_single_observation(
    msg_id: int,
    feat: dict[str, Any],
    audit: dict[str, Any],
    ident_to_inc: dict[str, set[str]],
    product_to_inc: dict[str, set[str]],
    malware_to_inc: dict[str, set[str]],
    actor_to_inc: dict[str, set[str]],
) -> dict[str, Any] | None:
    cve_match = _match_by_cve(msg_id, feat, audit, ident_to_inc)
    if cve_match:
        return cve_match
    return _match_by_entities(
        msg_id, feat, audit, product_to_inc, malware_to_inc, actor_to_inc
    )


def _match_uncertain_observations(
    obs_rows: list[Any],
    ident_to_inc: dict[str, set[str]],
    product_to_inc: dict[str, set[str]],
    malware_to_inc: dict[str, set[str]],
    actor_to_inc: dict[str, set[str]],
) -> tuple[list[dict[str, Any]], int]:
    roundup_terms = (
        "tổng hợp", "điểm tin", "roundup", "recap", "weekly review", "daily review", "top vulnerabilities"
    )
    merges: list[dict[str, Any]] = []
    skipped_roundup = 0

    for row in obs_rows:
        if isinstance(row, sqlite3.Row) or isinstance(row, dict):
            msg_id = row["message_id"]
            feat_str = row["features_json"]
            audit_str = row["audit_json"]
        else:
            msg_id, feat_str, audit_str = row[0], row[1], row[2]

        feat = json.loads(feat_str) if feat_str else {}
        audit = json.loads(audit_str) if audit_str else {}
        identifiers = feat.get("identifiers", [])
        products = feat.get("vendors_products", [])
        facts = feat.get("facts", [])

        evidence_texts = [str(ev).lower() for f in facts for ev in f.get("evidence", [])]
        full_text = " ".join(evidence_texts)

        unique_vendors = {p.split(";")[0].strip().lower() for p in products if ";" in p}
        cve_ident_count = sum(
            1 for ident in identifiers
            if re.match(r"^(CVE-\d{4}-\d+|GHSA-[A-Z0-9\-]+)$", str(ident).strip(), re.IGNORECASE)
        )
        is_roundup_fact = any(
            str(f.get("type", "")).lower() in {
                "roundup_report", "aggregate_report", "recap_summary",
                "aggregate_apt_report", "threat_report_statistics", "weekly_roundup",
            }
            for f in facts if isinstance(f, dict)
        )
        if (
            is_roundup_fact
            or (len(unique_vendors) >= 4 and not (1 <= cve_ident_count <= 2))
            or len(identifiers) >= 6
            or any(rt in full_text for rt in roundup_terms)
        ):
            skipped_roundup += 1
            continue

        match = _match_single_observation(
            msg_id, feat, audit, ident_to_inc, product_to_inc, malware_to_inc, actor_to_inc
        )
        if match:
            merges.append(match)

    return merges, skipped_roundup


def _execute_uncertain_merges(
    db_path: Path,
    by_inc: dict[str, list[dict[str, Any]]],
    inc_info: dict[str, dict[str, Any]],
    merges: list[dict[str, Any]],
    profile: str = "mti",
    *,
    create_backup: bool = True,
) -> dict[str, Any]:
    backup_file = create_safety_backup(db_path, tag="uncertain_merge") if create_backup else None
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys = ON")
        cur.execute("PRAGMA busy_timeout = 15000")
        cur.execute("BEGIN IMMEDIATE")

        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")

        for target_inc, items in by_inc.items():
            inc_data = inc_info[target_inc]
            curr_facts = list(inc_data["facts"])
            first_seen = inc_data["first_seen_at"]
            last_seen = inc_data["last_seen_at"]

            for item in items:
                mid = item["message_id"]
                ev_time = item["event_time"]
                c_url = item["canonical_url"]
                obs_facts = item["facts"]
                audit = item["audit"]

                if ev_time and ev_time < first_seen:
                    first_seen = ev_time
                if ev_time and ev_time > last_seen:
                    last_seen = ev_time

                for f in obs_facts:
                    f_val = f.get("value", "")
                    if f_val and not any(cf.get("value") == f_val for cf in curr_facts):
                        curr_facts.append(f)

                audit["decision_kind"] = "duplicate"
                audit["merged_into"] = target_inc
                audit["merge_reason"] = item["reason"]
                cur.execute(
                    "UPDATE observations SET incident_id = ?, decision = 'duplicate', audit_json = ? WHERE message_id = ?",
                    (target_inc, json.dumps(audit, ensure_ascii=False), mid),
                )
                try:
                    cur.execute(
                        "UPDATE observation_rule_decisions SET incident_id = ?, decision_kind = 'duplicate' WHERE message_id = ?",
                        (target_inc, mid),
                    )
                except sqlite3.OperationalError:
                    pass

                cur.execute(
                    "INSERT OR IGNORE INTO incident_sources(incident_id, message_id, canonical_url, source_role) VALUES (?, ?, ?, 'update')",
                    (target_inc, mid, c_url),
                )
                rev_id = f"rev-merge-obs-{mid}"
                cur.execute(
                    "INSERT OR IGNORE INTO incident_revisions(revision_id, incident_id, observed_at, material_facts_json, source_message_id) VALUES (?, ?, ?, ?, ?)",
                    (rev_id, target_inc, ev_time or now_iso, json.dumps(obs_facts, ensure_ascii=False), mid),
                )
                try:
                    cur.execute(
                        "INSERT OR IGNORE INTO observation_reviews(message_id, action, reason, actor, created_at, version) VALUES (?, 'merge', ?, 'auto_merge', ?, 'v1')",
                        (mid, f"Merged into {target_inc} via {item['reason']}", now_iso),
                    )
                except sqlite3.OperationalError:
                    pass

            cur.execute(
                "UPDATE incidents SET first_seen_at = ?, last_seen_at = ?, current_facts_json = ? WHERE incident_id = ?",
                (first_seen, last_seen, json.dumps(curr_facts, ensure_ascii=False), target_inc),
            )
            try:
                cur.execute(
                    "INSERT INTO incident_changes(incident_id, kind, changed_at) VALUES (?, 'sources_merged', ?)",
                    (target_inc, now_iso),
                )
            except sqlite3.OperationalError:
                pass

        conn.commit()
        fk_errors = cur.execute("PRAGMA foreign_key_check").fetchall()
        integrity = cur.execute("PRAGMA integrity_check").fetchall()
    finally:
        conn.close()

    return {
        "status": "ok",
        "profile": profile,
        "backup_file": str(backup_file) if backup_file else None,
        "merged_observations_count": len(merges),
        "enriched_incidents_count": len(by_inc),
        "foreign_key_errors": len(fk_errors),
        "integrity_check": integrity[0][0] if integrity else "unknown",
    }


def auto_merge_eligible_uncertain(
    db_path: Path,
    profile: str = "mti",
    *,
    execute: bool = True,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Scan uncertain observations and automatically merge those matching existing incidents."""
    if not db_path.exists():
        return {"status": "error", "message": f"Database not found at {db_path}"}

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()
        ident_to_inc, product_to_inc, malware_to_inc, actor_to_inc, inc_info = _build_incident_indexes(cur)
        has_reviews = (
            cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observation_reviews'"
            ).fetchone()
            is not None
        )
        if has_reviews:
            obs_rows = cur.execute(
                """
                SELECT message_id, features_json, audit_json
                FROM observations
                WHERE decision = 'uncertain' AND incident_id IS NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM observation_reviews r WHERE r.message_id = observations.message_id
                  )
                ORDER BY message_id ASC
                """
            ).fetchall()
        else:
            obs_rows = cur.execute(
                """
                SELECT message_id, features_json, audit_json
                FROM observations
                WHERE decision = 'uncertain' AND incident_id IS NULL
                ORDER BY message_id ASC
                """
            ).fetchall()
        merges, skipped_roundup = _match_uncertain_observations(
            obs_rows, ident_to_inc, product_to_inc, malware_to_inc, actor_to_inc
        )
    finally:
        conn.close()

    by_inc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in merges:
        by_inc[m["target_incident"]].append(m)

    if not execute:
        return {
            "status": "dry_run",
            "profile": profile,
            "total_uncertain_scanned": len(obs_rows),
            "skipped_roundup_count": skipped_roundup,
            "eligible_merges_count": len(merges),
            "target_incidents_count": len(by_inc),
            "planned_merges": [
                {
                    "target_incident": inc_id,
                    "identities": inc_info[inc_id]["ident"],
                    "merged_messages_count": len(items),
                    "sample_messages": [f"#{item['message_id']} ({item['reason']})" for item in items[:5]],
                }
                for inc_id, items in sorted(by_inc.items(), key=lambda x: len(x[1]), reverse=True)
            ],
            "note": "Re-run with execute=True to commit merges into state database.",
        }

    if not merges:
        return {
            "status": "ok",
            "profile": profile,
            "total_uncertain_scanned": len(obs_rows),
            "skipped_roundup_count": skipped_roundup,
            "merged_observations_count": 0,
            "enriched_incidents_count": 0,
        }

    return _execute_uncertain_merges(
        db_path, by_inc, inc_info, merges, profile=profile, create_backup=create_backup
    )


def prune_non_security_uncertain_noise(
    db_path: Path,
    profile: str = "mti",
    *,
    execute: bool = False,
    limit: int = 10000,
) -> dict[str, Any]:
    """Identify and prune non-security noise out of uncertain observations by marking them as excluded."""
    if not db_path.exists():
        return {"status": "error", "message": f"Database not found at {db_path}"}

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()
        has_reviews = (
            cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observation_reviews'"
            ).fetchone()
            is not None
        )
        if has_reviews:
            rows = cur.execute(
                """
                SELECT message_id, features_json, audit_json
                FROM observations
                WHERE decision = 'uncertain' AND incident_id IS NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM observation_reviews r WHERE r.message_id = observations.message_id
                  )
                ORDER BY message_id ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        else:
            rows = cur.execute(
                """
                SELECT message_id, features_json, audit_json
                FROM observations
                WHERE decision = 'uncertain' AND incident_id IS NULL
                ORDER BY message_id ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        generic_malware = _load_generic_malware_terms()
        roundup_fact_types = {
            "roundup_report", "aggregate_report", "recap_summary",
            "aggregate_apt_report", "threat_report_statistics", "weekly_roundup",
        }
        non_security_fact_types = {
            "telemetry_behavior", "regulatory_fine", "regulatory_proposal",
            "security_feature_change", "program_expansion", "law_enforcement_action",
            "policy_change", "product_update", "product_feature", "product_integration",
            "service_change", "issue_description", "incident_cause",
            "tool_introduction", "tool_overview", "tool_features", "defensive_tool",
            "methodology", "research_topic", "conviction_sentencing",
        }
        noise_ids: list[int] = []
        noise_samples: list[dict[str, Any]] = []

        for row in rows:
            mid = row["message_id"]
            feat = json.loads(row["features_json"]) if row["features_json"] else {}
            facts = feat.get("facts", [])
            fact_types = {
                str(f.get("type", "")).strip().lower()
                for f in facts
                if isinstance(f, dict) and str(f.get("type", "")).strip()
            }
            ev_text = " ".join(str(e) for f in facts for e in f.get("evidence", [])).lower()

            has_cve = any(str(i).upper().startswith(("CVE-", "GHSA-")) for i in feat.get("identifiers", []))
            matched_rules = bool(feat.get("matched_rule_ids"))
            specific_malware = [m for m in feat.get("malware", []) if str(m).strip().lower() not in generic_malware]
            actors = [a for a in feat.get("actors", []) if str(a).strip()]
            exploitation = [e for e in feat.get("exploitation", []) if str(e).strip()]
            has_kw = any(kw in ev_text for kw in (
                "vulnerability", "exploit", "cve-", "remote code execution",
                "privilege escalation", "zero-day", "0-day", "poc", "proof-of-concept",
                "denial of service", "ransomware", "backdoor", "trojan", "infostealer",
                "botnet", "credential dumping", "sql injection", "buffer overflow",
            ))

            is_unmatched_roundup = (not matched_rules) and bool(fact_types & roundup_fact_types)
            is_non_security_fact = (
                (not matched_rules)
                and (not has_cve)
                and (not specific_malware)
                and (not actors)
                and (not exploitation)
                and bool(fact_types & non_security_fact_types)
            )
            is_generic_noise = (
                not has_cve
                and not matched_rules
                and not specific_malware
                and not actors
                and not exploitation
                and not has_kw
            )

            if is_unmatched_roundup or is_non_security_fact or is_generic_noise:
                noise_ids.append(mid)
                if len(noise_samples) < 5:
                    fact_preview = "; ".join(str(f.get("value", "")) for f in facts if isinstance(f, dict))[:100]
                    noise_samples.append({
                        "message_id": mid,
                        "products": feat.get("vendors_products", [])[:2],
                        "summary": fact_preview or (feat.get("impact", ["No summary"])[0]),
                    })
    finally:
        conn.close()

    if not execute:
        return {
            "status": "dry_run",
            "profile": profile,
            "total_uncertain_scanned": len(rows),
            "noise_count": len(noise_ids),
            "retained_uncertain_count": len(rows) - len(noise_ids),
            "sample_noise": noise_samples,
            "note": "Re-run with execute=True (or CLI flag --execute) to convert non-security noise to excluded.",
        }

    backup_path = create_safety_backup(db_path, tag="prune_noise")
    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys = ON")
        cur.execute("PRAGMA busy_timeout = 15000")
        cur.execute("BEGIN IMMEDIATE")

        for mid in noise_ids:
            # Load existing audit_json to preserve properties
            row = cur.execute("SELECT audit_json FROM observations WHERE message_id = ?", (mid,)).fetchone()
            audit = json.loads(row[0]) if (row and row[0]) else {}
            audit["decision_kind"] = "excluded"
            audit["reason_codes"] = ["non_security_noise_pruned"]

            cur.execute(
                "UPDATE observations SET decision = 'excluded', audit_json = ? WHERE message_id = ?",
                (json.dumps(audit, ensure_ascii=False), mid),
            )
            try:
                cur.execute(
                    "UPDATE observation_rule_decisions SET decision_kind = 'excluded' WHERE message_id = ?",
                    (mid,),
                )
            except sqlite3.OperationalError:
                pass

            try:
                cur.execute(
                    """
                    INSERT OR IGNORE INTO observation_reviews(message_id, action, reason, actor, created_at, version)
                    VALUES (?, 'ignore', 'non_security_noise_pruned', 'automation', ?, 'v1')
                    """,
                    (mid, now_iso),
                )
            except sqlite3.OperationalError:
                pass

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {
        "status": "success",
        "profile": profile,
        "backup_created": str(backup_path),
        "total_uncertain_scanned": len(rows),
        "pruned_noise_count": len(noise_ids),
        "retained_uncertain_count": len(rows) - len(noise_ids),
    }


from mbi.adapters.state.profile_paths import (
    get_profile_db_path,
    get_profile_lock_path,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_CVE_PATTERN = re.compile(r"CVE-\d{4}-\d+", re.IGNORECASE)


def _load_incidents_meta(
    conn: sqlite3.Connection, hours: int = 0
) -> dict[str, dict[str, Any]]:
    c = conn.cursor()
    query = """
        SELECT i.incident_id, i.first_seen_at, i.last_seen_at, i.identity_json, i.current_facts_json,
               COUNT(o.message_id) as obs_count
        FROM incidents i
        LEFT JOIN observations o ON i.incident_id = o.incident_id
    """
    params: list[Any] = []
    if hours > 0:
        cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
        query += " WHERE i.last_seen_at >= ?"
        params.append(cutoff)
    query += " GROUP BY i.incident_id ORDER BY i.first_seen_at ASC"

    rows = c.execute(query, params).fetchall()
    incidents_meta: dict[str, dict[str, Any]] = {}
    for inc_id, first_seen, last_seen, id_json, facts_json, obs_count in rows:
        idents = json.loads(id_json) if id_json else []
        facts = json.loads(facts_json) if facts_json else []
        full_text = " ".join(
            [str(x) for x in idents]
            + [str(f.get("value", "")) for f in facts if isinstance(f, dict)]
        )
        cves = sorted(set(m.upper() for m in _CVE_PATTERN.findall(full_text)))
        incidents_meta[inc_id] = {
            "incident_id": inc_id,
            "first_seen": first_seen,
            "last_seen": last_seen,
            "identities": idents,
            "cves": cves,
            "obs_count": obs_count,
            "text": full_text,
        }
    return incidents_meta


def _cluster_by_cve(
    incidents_meta: dict[str, dict[str, Any]],
    union_fn: Any,
) -> None:
    cve_to_ids: dict[str, set[str]] = defaultdict(set)
    for inc_id, meta in incidents_meta.items():
        if 0 < len(meta["cves"]) <= 4:
            for cve in meta["cves"]:
                cve_to_ids[cve].add(inc_id)

    for _cve, ids in cve_to_ids.items():
        if len(ids) > 1:
            id_list = sorted(ids)
            for idx in range(1, len(id_list)):
                union_fn(id_list[0], id_list[idx])


def _cluster_by_ttl_and_campaigns(
    conn: sqlite3.Connection,
    incidents_meta: dict[str, dict[str, Any]],
    union_fn: Any,
) -> None:
    c = conn.cursor()
    try:
        ttl_rows = c.execute("""
            SELECT message_id, incident_id, audit_json
            FROM observations
            WHERE audit_json LIKE '%ttl_expired%' AND incident_id IS NOT NULL
        """).fetchall()

        for _mid, inc_id, audit_raw in ttl_rows:
            if inc_id not in incidents_meta:
                continue
            audit = json.loads(audit_raw) if audit_raw else {}
            cands = [cand for cand in audit.get("candidate_ids", []) if cand in incidents_meta]
            if len(cands) == 1:
                cand_id = cands[0]
                if len(incidents_meta[inc_id]["cves"]) <= 4 and len(incidents_meta[cand_id]["cves"]) <= 4:
                    union_fn(inc_id, cand_id)
    except sqlite3.OperationalError:
        pass

    teams_adcs = [
        inc_id for inc_id, meta in incidents_meta.items()
        if any("teams" in str(x).lower() for x in meta["identities"])
        and any("ad cs" in str(x).lower() or "certificate services" in str(x).lower() for x in meta["identities"])
    ]
    if len(teams_adcs) > 1:
        for idx in range(1, len(teams_adcs)):
            union_fn(teams_adcs[0], teams_adcs[idx])


_UBIQUITOUS_CAMPAIGN_TOKENS = frozenset({
    "inc", "tor", "api", "ai", "llm", "unknown", "n/a", "none", "null",
    "cobalt strike", "xmrig", "gh0st rat", "asyncrat", "remcos", "redline",
    "lumma", "agent tesla", "mimikatz", "metasploit", "sliver", "adaptixc2",
    "nmap", "powershell", "python", "anydesk", "impacket", "adrecon",
    "microsoft; windows", "microsoft; windows 10", "microsoft; windows 11",
    "microsoft; microsoft 365", "microsoft; exchange server", "microsoft; azure",
    "microsoft; onedrive", "microsoft; powershell", "microsoft; microsoft defender",
    "microsoft; ad cs", "anydesk; anydesk",
    "github; github", "github; github actions", "github; github enterprise server",
    "gitlab; gitlab", "node.js; node.js", "hashicorp; terraform",
    "google; chrome", "google; android", "google; google cloud",
    "google; google kubernetes engine", "kubernetes; kubernetes",
    "apple; ios", "apple; macos", "linux; linux", "linux; linux kernel",
    "oracle; oracle", "cisa; cisa kev",
})
_RELEASE_CYCLE_KEY_RE = re.compile(r"^[a-z0-9-]+:\d{4}-\d{2}$", re.IGNORECASE)
_EXPLOIT_NICK_RE = re.compile(r"^[a-z0-9]+(?:2shell|4shell|bleed|pocalypse)$", re.IGNORECASE)
_PLACEHOLDER_CVE_RE = re.compile(r"^CVE-\d{4}-(?:X+|0{4,})$", re.IGNORECASE)
_EXACT_CVE_RE = re.compile(r"^CVE-\d{4}-\d+$", re.IGNORECASE)


def _parse_iso_ts(raw: str) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def _normalize_campaign_token(raw: str) -> str:
    token = " ".join(str(raw or "").strip().lower().split())
    if ";" in token and token.endswith("s") and not token.endswith(("ss", "us", "is", "windows", "macos", "ios")):
        prefix, product = token.split(";", 1)
        if len(product.strip()) >= 8 and " " in product.strip():
            token = f"{prefix.strip()}; {product.strip()[:-1]}"
    return token


def _within_window_days(
    a_start: datetime | None,
    a_end: datetime | None,
    b_start: datetime | None,
    b_end: datetime | None,
    max_days: int = 14,
) -> bool:
    if a_start is None or b_start is None:
        return True
    a_hi = a_end or a_start
    b_hi = b_end or b_start
    if a_hi < b_start:
        gap = (b_start - a_hi).total_seconds()
    elif b_hi < a_start:
        gap = (a_start - b_hi).total_seconds()
    else:
        gap = 0.0
    return gap <= max_days * 86400


def _cluster_by_campaign_entities(
    incidents_meta: dict[str, dict[str, Any]],
    union_fn: Any,
    max_gap_days: int = 14,
) -> None:
    """Cluster non-CVE and split campaign incidents via shared rare entities or release/exploit keys."""
    generic_malware = _load_generic_malware_terms()
    skip_tokens = generic_malware | _UBIQUITOUS_CAMPAIGN_TOKENS

    extracted: dict[str, tuple[set[str], set[str], set[str], datetime | None, datetime | None]] = {}
    token_index: dict[str, list[str]] = defaultdict(list)

    for inc_id, meta in incidents_meta.items():
        cves = {c.upper() for c in meta.get("cves", []) if not _PLACEHOLDER_CVE_RE.match(c)}
        idents = meta.get("identities", [])
        if len(cves) > 4 or len(idents) >= 25:
            continue

        specific_tokens: set[str] = set()
        campaign_keys: set[str] = set()
        for raw_ident in idents:
            raw_str = str(raw_ident or "").strip()
            if not raw_str or _PLACEHOLDER_CVE_RE.match(raw_str) or _EXACT_CVE_RE.match(raw_str):
                continue
            norm = _normalize_campaign_token(raw_str)
            if len(norm) < 4 or norm in skip_tokens:
                continue
            if _RELEASE_CYCLE_KEY_RE.match(norm) or _EXPLOIT_NICK_RE.match(norm):
                campaign_keys.add(norm)
            else:
                specific_tokens.add(norm)

        if not specific_tokens and not campaign_keys:
            continue

        start_dt = _parse_iso_ts(meta.get("first_seen", ""))
        end_dt = _parse_iso_ts(meta.get("last_seen", ""))
        extracted[inc_id] = (specific_tokens, campaign_keys, cves, start_dt, end_dt)
        for tok in specific_tokens | campaign_keys:
            token_index[tok].append(inc_id)

    candidate_pairs: set[tuple[str, str]] = set()
    for members in token_index.values():
        if not (2 <= len(members) <= 10):
            continue
        sorted_members = sorted(members)
        for idx, left in enumerate(sorted_members):
            for right in sorted_members[idx + 1:]:
                candidate_pairs.add((left, right))

    for left, right in candidate_pairs:
        toks_a, keys_a, cves_a, start_a, end_a = extracted[left]
        toks_b, keys_b, cves_b, start_b, end_b = extracted[right]
        if cves_a and cves_b and cves_a.isdisjoint(cves_b):
            continue
        if not _within_window_days(start_a, end_a, start_b, end_b, max_days=max_gap_days):
            continue
        shared_keys = keys_a & keys_b
        shared_tokens = toks_a & toks_b
        if shared_keys or len(shared_tokens) >= 2:
            union_fn(left, right)


def compute_eligible_merge_plans(
    db_path: Path,
    hours: int = 0,
    threshold: float = 0.72,
) -> list[dict[str, Any]]:
    """Compute eligible merge clusters using CVE overlap, TTL expiry, and campaign union-find."""
    del threshold
    conn = sqlite3.connect(db_path)
    try:
        incidents_meta = _load_incidents_meta(conn, hours=hours)
        parent = {inc_id: inc_id for inc_id in incidents_meta}

        def find(i: str) -> str:
            if parent[i] == i:
                return i
            parent[i] = find(parent[i])
            return parent[i]

        def union(i: str, j: str) -> None:
            root_i = find(i)
            root_j = find(j)
            if root_i != root_j:
                parent[root_i] = root_j

        _cluster_by_cve(incidents_meta, union)
        _cluster_by_ttl_and_campaigns(conn, incidents_meta, union)
        _cluster_by_campaign_entities(incidents_meta, union)
    finally:
        conn.close()

    groups: dict[str, list[str]] = defaultdict(list)
    for inc_id in incidents_meta:
        root = find(inc_id)
        groups[root].append(inc_id)

    merge_plans: list[dict[str, Any]] = []
    for _root, members in groups.items():
        if len(members) > 1:
            canonical = max(
                members,
                key=lambda m: (incidents_meta[m]["obs_count"], -len(incidents_meta[m]["first_seen"])),
            )
            merges = [m for m in members if m != canonical]
            merge_plans.append({
                "canonical": canonical,
                "merges": merges,
                "cves": sorted(set(cve for m in members for cve in incidents_meta[m]["cves"])),
                "identities": list(
                    dict.fromkeys(ident for m in members for ident in incidents_meta[m]["identities"])
                ),
                "member_count": len(members),
            })

    return merge_plans

