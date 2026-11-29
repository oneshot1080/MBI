"""Bounded incident page selection; render only the selected IDs."""

import json
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any


def select_incident_page(
    db: Path,
    *,
    limit: int = 12,
    sort: str = "latest",
    after: Sequence[Any] | None = None,
    unread: bool = False,
    severity: str | None = None,
    from_time: Any = None,
    to_time: Any = None,
    current_priorities: Mapping[str, Any] | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    if sort not in {"latest", "severity"}:
        raise ValueError("invalid sort")
    limit = max(1, min(int(limit), 100))
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as c:
        c.execute("BEGIN")
        has_workflow = c.execute(
            "SELECT 1 FROM sqlite_master WHERE name='incident_changes'"
        ).fetchone()
        changes = (
            "COALESCE((SELECT MAX(sequence) FROM incident_changes WHERE incident_id=i.incident_id),0)"
            if has_workflow
            else "0"
        )
        reads = (
            "COALESCE((SELECT sequence FROM incident_reads WHERE incident_id=i.incident_id),0)"
            if has_workflow
            else "0"
        )
        rank = "CASE UPPER(TRIM(priority)) WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 WHEN 'LOW' THEN 3 ELSE NULL END"
        cte = f"""WITH configured AS (SELECT key rule_id,json_extract(value,'$.priority') priority FROM json_each(?)),
          priorities AS (
            SELECT d.incident_id, COALESCE(NULLIF(json_extract(r.value,'$.priority'),''),m.priority) priority
            FROM observation_rule_decisions d LEFT JOIN rule_policy_snapshots s ON s.policy_hash=d.policy_hash
            LEFT JOIN json_each(CASE WHEN json_valid(s.payload_json) THEN s.payload_json ELSE '{{}}' END,'$.rules') r ON json_extract(r.value,'$.id')=d.rule_id
            LEFT JOIN configured m ON m.rule_id=d.rule_id),
          ranked AS (SELECT i.incident_id,i.last_seen_at,i.identity_json,i.current_facts_json,{changes} change_sequence,{reads} read_sequence,
            CASE WHEN EXISTS(SELECT 1 FROM observation_rule_decisions d WHERE d.incident_id=i.incident_id)
            THEN COALESCE((SELECT MIN({rank}) FROM priorities WHERE incident_id=i.incident_id),
              (SELECT MIN(CASE UPPER(json_extract(features_json,'$.priority')) WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 WHEN 'LOW' THEN 3 ELSE NULL END) FROM observations WHERE incident_id=i.incident_id AND json_valid(features_json)),99)
            ELSE 99 END severity_rank FROM incidents i)
        """  # nosec B608
        params: list[Any] = [json.dumps(current_priorities or {})]
        conditions = []
        if unread:
            conditions.append("change_sequence>read_sequence")
        if severity:
            conditions.append("severity_rank=?")
            params.append(
                {"critical": 0, "high": 1, "medium": 2, "low": 3}.get(severity.lower(), 99)
            )
        if from_time:
            conditions.append("julianday(last_seen_at)>=julianday(?)")
            params.append(from_time)
        if to_time:
            conditions.append("julianday(last_seen_at)<=julianday(?)")
            params.append(to_time)
        if search:
            search_pat = f"%{search.strip().lower()}%"
            conditions.append("""(
                LOWER(incident_id) LIKE ?
                OR LOWER(identity_json) LIKE ?
                OR LOWER(current_facts_json) LIKE ?
                OR EXISTS (
                    SELECT 1 FROM observations o
                    WHERE o.incident_id = ranked.incident_id
                      AND (LOWER(o.features_json) LIKE ? OR LOWER(o.audit_json) LIKE ?)
                )
            )""")
            params.extend([search_pat, search_pat, search_pat, search_pat, search_pat])
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        count_sql = cte + "SELECT COUNT(*) FROM ranked" + where  # nosec B608
        total = c.execute(count_sql, params).fetchone()[0]
        if after:
            if sort == "latest":
                if len(after) != 2 or not all(isinstance(v, str) for v in after):
                    raise ValueError("invalid cursor")
                conditions.append("(last_seen_at < ? OR (last_seen_at = ? AND incident_id < ?))")
                params.extend((after[0], after[0], after[1]))
            else:
                if (
                    len(after) != 3
                    or type(after[0]) is not int
                    or not all(isinstance(v, str) for v in after[1:])
                ):
                    raise ValueError("invalid cursor")
                conditions.append(
                    "(severity_rank > ? OR (severity_rank = ? AND (last_seen_at < ? OR (last_seen_at = ? AND incident_id > ?))))"
                )
                params.extend((after[0], after[0], after[1], after[1], after[2]))
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        order = (
            "last_seen_at DESC,incident_id DESC"
            if sort == "latest"
            else "severity_rank ASC,last_seen_at DESC,incident_id ASC"
        )
        page_sql = (
            cte
            + f"SELECT incident_id,last_seen_at,severity_rank,change_sequence,read_sequence FROM ranked{where} ORDER BY {order} LIMIT ?"  # nosec B608
        )
        rows = c.execute(page_sql, [*params, limit + 1]).fetchall()
        page = rows[:limit]
        key = None
        if len(rows) > limit:
            row = page[-1]
            key = [row[1], row[0]] if sort == "latest" else [row[2], row[1], row[0]]
        return {
            "ids": [row[0] for row in page],
            "total": total,
            "next_key": key,
            "read_state": {
                row[0]: {"change_sequence": row[3], "unread": row[3] > row[4]} for row in page
            },
        }
