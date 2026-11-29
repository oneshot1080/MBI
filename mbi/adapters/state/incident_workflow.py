"""Local operator workflow over the existing incident registry; no publishing."""

import hashlib
import json
import re
import sqlite3
import uuid
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from mbi.adapters.state.incident_management import (
    load_raw_message_texts,
    merge_incidents,
    split_incident,
)
from mbi.adapters.state.sqlite_store import SQLiteIncidentRepository, _facts_from_json
from mbi.domain.incidents import Incident, IncidentRevision

_TABLES = (
    "incidents",
    "observations",
    "incident_revisions",
    "incident_sources",
    "incident_rule_state",
    "observation_rule_decisions",
    "incident_identities",
    "incident_semantic_vectors",
    "incident_redirects",
)


def _open(db: Path, *, readonly: bool = False) -> sqlite3.Connection:
    if not db.is_file():
        raise ValueError("database does not exist")
    c = sqlite3.connect(db.resolve().as_uri() + ("?mode=ro" if readonly else "?mode=rw"), uri=True)
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=15000")
    return c


@contextmanager
def _write(db: Path) -> Iterator[sqlite3.Connection]:
    with closing(_open(db)) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.commit()
        except BaseException:
            if c.in_transaction:
                c.rollback()
            raise


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _snapshot(c: sqlite3.Connection, ids: Sequence[str]) -> dict[str, list[list[Any]]]:
    marks = ",".join("?" for _ in ids)
    result: dict[str, list[list[Any]]] = {}
    for table in _TABLES:
        where = f"incident_id IN ({marks})"
        values: Sequence[str] = ids
        if table == "incident_redirects":
            where = f"source_id IN ({marks}) OR target_id IN ({marks})"
            values = [*ids, *ids]
        query = f"SELECT * FROM {table} WHERE {where}"  # nosec B608
        rows = c.execute(query, values).fetchall()
        result[table] = sorted([list(row) for row in rows], key=lambda row: json.dumps(row))
    return result


def unread_state(db: Path, incident_id: str) -> dict[str, int | bool]:
    with closing(_open(db, readonly=True)) as c:
        sequence = c.execute(
            "SELECT COALESCE(MAX(sequence),0) FROM incident_changes WHERE incident_id=?",
            (incident_id,),
        ).fetchone()[0]
        row = c.execute(
            "SELECT sequence FROM incident_reads WHERE incident_id=?", (incident_id,)
        ).fetchone()
        return {
            "sequence": sequence,
            "read_sequence": row[0] if row else 0,
            "unread": sequence > (row[0] if row else 0),
        }


def mark_read(db: Path, incident_id: str, sequence: int) -> None:
    if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 0:
        raise ValueError("sequence must be a nonnegative integer")
    with _write(db) as c:
        if not c.execute("SELECT 1 FROM incidents WHERE incident_id=?", (incident_id,)).fetchone():
            raise ValueError("incident not found")
        highest = c.execute(
            "SELECT COALESCE(MAX(sequence),0) FROM incident_changes WHERE incident_id=?",
            (incident_id,),
        ).fetchone()[0]
        if sequence > highest:
            raise ValueError("sequence is newer than this incident")
        c.execute(
            "INSERT INTO incident_reads VALUES(?,?) ON CONFLICT(incident_id) DO UPDATE SET sequence=MAX(sequence,excluded.sequence)",
            (incident_id, sequence),
        )


def _review_version(c: sqlite3.Connection, row: Sequence[Any]) -> str:
    audit = json.loads(row[4])
    ids = [i for i in audit.get("candidate_ids", []) if isinstance(i, str)]
    last = c.execute(
        "SELECT COALESCE(MAX(review_id),0) FROM observation_reviews WHERE message_id=?", (row[0],)
    ).fetchone()[0]
    return _digest([list(row), last, _snapshot(c, ids) if ids else {}])


def extract_observation_summary(
    features: dict[str, Any], audit: dict[str, Any]
) -> str:
    """Extract or synthesize a concise informative Vietnamese summary from observation features."""
    if features.get("summary"):
        return str(features["summary"])
    if audit.get("canonical_summary"):
        return str(audit["canonical_summary"])

    facts = features.get("facts", [])
    if isinstance(facts, list) and facts:
        # Priority 1: A fact that explicitly discusses vulnerabilities, malware, exploitation, or campaign
        for fact in facts:
            if isinstance(fact, dict):
                ftype = str(fact.get("type", "")).lower()
                val = str(fact.get("value", "")).strip()
                evidence_list = fact.get("evidence", [])
                ev = str(evidence_list[0]).strip().strip('“”"\'') if (isinstance(evidence_list, list) and evidence_list and evidence_list[0]) else ""
                target_text = ev if len(ev) > 15 else val
                if any(k in ftype for k in ("vulnerability", "exploitation", "malware", "incident", "campaign")) or any(k in target_text.lower() for k in ("cve-", "lỗ hổng", "khai thác", "phát hiện", "chiến dịch")):
                    if len(target_text) > 15:
                        return target_text

        # Priority 2: Any fact with substantial evidence or value
        for fact in facts:
            if isinstance(fact, dict):
                evidence_list = fact.get("evidence", [])
                if isinstance(evidence_list, list) and evidence_list and evidence_list[0]:
                    text = str(evidence_list[0]).strip().strip('“”"\'')
                    if len(text) > 15:
                        return text
                val = str(fact.get("value", "")).strip()
                if len(val) > 15:
                    return val
        first = facts[0]
        if isinstance(first, dict):
            val = first.get("value") or (first.get("evidence", [""])[0] if first.get("evidence") else "")
            if val:
                return str(val).strip().strip('“”"\'')

    # Fallback to key structured attributes
    impact = features.get("impact", [])
    exploitation = features.get("exploitation", [])
    products = features.get("vendors_products", [])
    identifiers = features.get("identifiers", [])
    malware = features.get("malware", [])
    actors = features.get("actors", [])

    parts = []
    if identifiers:
        parts.append(f"Mã lỗi: {', '.join(identifiers)}")
    if malware:
        parts.append(f"Mã độc: {', '.join(malware)}")
    if actors:
        parts.append(f"Tác nhân: {', '.join(actors)}")
    if products:
        parts.append(f"Sản phẩm: {', '.join(products)}")
    if impact:
        parts.append(f"Tác động: {impact[0] if isinstance(impact, list) else impact}")
    elif exploitation:
        parts.append(f"Khai thác: {exploitation[0] if isinstance(exploitation, list) else exploitation}")

    if parts:
        return " · ".join(parts)
    return ""


def list_review_queue(
    db: Path,
    *,
    limit: int = 25,
    after: int = 0,
    reason: str | None = None,
    order: str = "desc",
    tier: str | None = None,
    hours: int | None = None,
) -> dict[str, Any]:
    limit = max(1, min(100, int(limit)))
    with closing(_open(db, readonly=True)) as c:
        c.execute("BEGIN")
        query = """WITH pending AS (SELECT o.*,
          CASE WHEN json_valid(features_json) THEN features_json ELSE '{}' END f,
          CASE WHEN json_valid(audit_json) THEN audit_json ELSE '{}' END a,
          (NOT json_valid(features_json) OR NOT json_valid(audit_json)) invalid_audit
          FROM observations o
          WHERE NOT EXISTS(SELECT 1 FROM observation_reviews r WHERE r.message_id=o.message_id)
            AND COALESCE(o.decision, '') != 'excluded'
          ), flagged AS (SELECT *,
          (decision='uncertain' OR (incident_id IS NULL AND COALESCE(decision, '') != 'excluded')) uncertain,
          ((incident_id IS NULL AND COALESCE(json_array_length(a,'$.candidate_ids'),0)>1) OR EXISTS(SELECT 1 FROM json_each(a,'$.reason_codes') rc WHERE rc.value IN ('multiple_candidates','ambiguous_identity'))) multiple_candidates,
          ((incident_id IS NULL AND COALESCE(json_array_length(f,'$.identifiers'),0)=0 AND COALESCE(json_array_length(f,'$.actors'),0)=0 AND COALESCE(json_array_length(f,'$.malware'),0)=0 AND COALESCE(json_array_length(f,'$.victims'),0)=0 AND COALESCE(json_array_length(f,'$.vendors_products'),0)=0 AND NOT EXISTS(SELECT 1 FROM json_each(f,'$.identity_by_rule'))) OR EXISTS(SELECT 1 FROM json_each(a,'$.reason_codes') rc WHERE rc.value='missing_identity')) missing_identity,
          (EXISTS(SELECT 1 FROM json_each(f,'$.facts') fact WHERE json_extract(fact.value,'$.claim_status')='unknown' OR json_extract(fact.value,'$.type') IS NULL) OR EXISTS(SELECT 1 FROM json_each(a,'$.reason_codes') rc WHERE rc.value IN ('unknown_fact','unknown_fact_type'))) unknown_fact,
          (COALESCE(json_array_length(f,'$.identifiers'),0)>0 OR COALESCE(json_array_length(f,'$.matched_rule_ids'),0)>0) is_high_tier
          FROM pending) SELECT message_id,incident_id,features_json,decision,audit_json,is_high_tier FROM flagged
          WHERE (uncertain OR multiple_candidates OR missing_identity OR unknown_fact OR invalid_audit)"""
        allowed_flags = {
            "uncertain",
            "multiple_candidates",
            "missing_identity",
            "unknown_fact",
            "invalid_audit",
        }
        allowed_audit_codes = {
            "no_rule_match",
            "below_duplicate_threshold",
            "dedup_disabled",
            "ambiguous_identity",
            "no_candidate",
            "unknown_fact_type",
        }
        params = []
        if reason:
            if reason in allowed_flags:
                query += f" AND {reason}"
            elif reason in allowed_audit_codes:
                query += " AND EXISTS(SELECT 1 FROM json_each(a,'$.reason_codes') rc WHERE rc.value = ?)"
                params.append(reason)
            else:
                raise ValueError("invalid review reason")
        if tier == "HIGH":
            query += " AND is_high_tier = 1"
        elif tier == "MEDIUM":
            query += " AND is_high_tier = 0"
        if hours is not None and int(hours) > 0:
            cutoff = (datetime.now(UTC) - timedelta(hours=int(hours))).isoformat().replace("+00:00", "Z")
            query += " AND (json_extract(audit_json, '$.published_at') >= ? OR json_extract(audit_json, '$.published_at') IS NULL)"
            params.append(cutoff)

        total_sql = "SELECT COUNT(*) FROM (" + query + ")"  # nosec B608
        total = c.execute(total_sql, params).fetchone()[0]
        high_sql = "SELECT COUNT(*) FROM (" + query + ") WHERE is_high_tier = 1"  # nosec B608
        high_tier_total = c.execute(high_sql, params).fetchone()[0]

        is_asc = str(order).lower() == "asc"
        after_val = int(after) if after else 0
        if is_asc:
            if after_val > 0:
                rows_query = query + " AND message_id > ? ORDER BY message_id ASC LIMIT ?"
                rows_params = params + [after_val, limit + 1]
            else:
                rows_query = query + " ORDER BY message_id ASC LIMIT ?"
                rows_params = params + [limit + 1]
        else:
            if after_val > 0:
                rows_query = query + " AND message_id < ? ORDER BY message_id DESC LIMIT ?"
                rows_params = params + [after_val, limit + 1]
            else:
                rows_query = query + " ORDER BY message_id DESC LIMIT ?"
                rows_params = params + [limit + 1]

        rows = c.execute(rows_query, rows_params).fetchall()
        items = []
        for row in rows:
            reason_codes_list: list[str] = []
            try:
                features, audit = json.loads(row[2]), json.loads(row[4])
                reason_codes_list = [
                    str(code).strip()
                    for code in (audit.get("reason_codes", []) if isinstance(audit, dict) else [])
                    if str(code).strip()
                ]
                reasons = []
                if row[3] == "uncertain" or (row[1] is None and row[3] != "excluded"):
                    reasons.append("uncertain")
                if (
                    (row[1] is None and len(audit.get("candidate_ids", [])) > 1)
                    or "multiple_candidates" in reason_codes_list
                    or "ambiguous_identity" in reason_codes_list
                ):
                    reasons.append("multiple_candidates")
                if (
                    row[1] is None
                    and not any(
                        features.get(key)
                        for key in ("identifiers", "actors", "malware", "victims", "vendors_products", "identity_by_rule")
                    )
                ) or "missing_identity" in reason_codes_list:
                    reasons.append("missing_identity")
                if any(
                    f.get("claim_status") == "unknown" or not f.get("type")
                    for f in features.get("facts", [])
                ) or "unknown_fact" in reason_codes_list or "unknown_fact_type" in reason_codes_list:
                    reasons.append("unknown_fact")
                version = _review_version(c, row[:5])
                raw_candidates = audit.get("candidate_ids", [])
                if isinstance(raw_candidates, list) and raw_candidates:
                    audit = {
                        **audit,
                        "candidate_ids": list(
                            dict.fromkeys(
                                _resolve_incident_id(c, cid)
                                for cid in raw_candidates
                                if isinstance(cid, str) and cid
                            )
                        ),
                    }
            except (ValueError, TypeError, AttributeError):
                features, audit, reasons = {}, {}, ["invalid_audit"]
                version = _digest(list(row[:5]))
            if reasons and (not reason or reason in reasons or reason in reason_codes_list):
                item_tier = "HIGH" if bool(row[5]) else "MEDIUM"
                summary = extract_observation_summary(features, audit)
                published_at = audit.get("published_at") if isinstance(audit, dict) else None
                items.append(
                    {
                        "message_id": row[0],
                        "incident_id": row[1],
                        "decision": row[3],
                        "reasons": reasons,
                        "audit": audit,
                        "features": features,
                        "version": version,
                        "tier": item_tier,
                        "summary": summary,
                        "published_at": published_at,
                    }
                )
        page = items[:limit]
        raw_texts = load_raw_message_texts(c, [entry["message_id"] for entry in page])
        for entry in page:
            entry["raw_text"] = raw_texts.get(entry["message_id"])
        return {
            "items": page,
            "total": total,
            "high_tier_total": high_tier_total,
            "next_cursor": page[-1]["message_id"] if page and len(rows) > limit else None,
        }


def review_observation(
    db: Path,
    message_id: int,
    *,
    action: str,
    reason: str,
    version: str,
    incident_id: str | None = None,
) -> dict[str, Any]:
    if (
        action not in {"ignore", "link", "create"}
        or not isinstance(reason, str)
        or not reason.strip()
    ):
        raise ValueError("review requires an action and a reason")
    with _write(db) as c:
        row = c.execute("SELECT * FROM observations WHERE message_id=?", (message_id,)).fetchone()
        if row is None or _review_version(c, row) != version:
            raise ValueError("observation or candidates changed; reload review")
        features, audit = json.loads(row[2]), json.loads(row[4])
        @contextmanager
        def session() -> Iterator[sqlite3.Connection]:
            yield c

        repository = SQLiteIncidentRepository(session)
        now = datetime.now(UTC)

        if action == "link":
            allowed_candidates = {
                _resolve_incident_id(c, cid)
                for cid in audit.get("candidate_ids", [])
                if isinstance(cid, str) and cid
            }
            resolved_target = (
                _resolve_incident_id(c, incident_id) if isinstance(incident_id, str) and incident_id else None
            )
            if (
                not resolved_target
                or (
                    resolved_target not in allowed_candidates
                    and incident_id not in audit.get("candidate_ids", [])
                )
                or not c.execute(
                    "SELECT 1 FROM incidents WHERE incident_id=?", (resolved_target,)
                ).fetchone()
            ):
                raise ValueError("select an existing candidate from the preview")
            incident_id = resolved_target
            existing_inc = repository.get(incident_id)
            if existing_inc is not None:
                placeholders = {"chưa rõ", "chua ro", "unknown", "none", "n/a", ""}
                combined_keys = list(existing_inc.identity_keys)
                seen_norms = {k.strip().upper() for k in combined_keys if k}
                rule_vals = [
                    v
                    for mapping in (features.get("identity_by_rule") or {}).values()
                    if isinstance(mapping, dict)
                    for v in mapping.values()
                    if isinstance(v, str)
                ]
                for raw_val in (
                    *(features.get("identifiers") or ()),
                    *(features.get("actors") or ()),
                    *(features.get("malware") or ()),
                    *(features.get("vendors_products") or ()),
                    *rule_vals,
                ):
                    if not isinstance(raw_val, str):
                        continue
                    cleaned = raw_val.strip()
                    if not cleaned or cleaned.lower() in placeholders:
                        continue
                    norm = cleaned.upper()
                    if norm not in seen_norms:
                        seen_norms.add(norm)
                        combined_keys.append(cleaned)
                raw_facts_list = [
                    f for f in (features.get("facts") or ())
                    if isinstance(f, dict) and str(f.get("type") or "").strip() and str(f.get("value") or "").strip()
                ]
                obs_facts = _facts_from_json(json.dumps(raw_facts_list)) if raw_facts_list else ()
                existing_fact_keys = {
                    (f.type.strip().lower(), " ".join(f.value.strip().split()), f.claim_status.strip().lower())
                    for f in existing_inc.current_facts
                }
                added_facts = tuple(
                    f for f in obs_facts
                    if (f.type.strip().lower(), " ".join(f.value.strip().split()), f.claim_status.strip().lower())
                    not in existing_fact_keys
                )
                merged_facts_map = {
                    (f.type.strip().lower(), " ".join(f.value.strip().split()), f.claim_status.strip().lower()): f
                    for f in (*existing_inc.current_facts, *obs_facts)
                }
                merged_facts = tuple(
                    sorted(
                        merged_facts_map.values(),
                        key=lambda f: (f.type.strip().lower(), f.value.strip(), f.claim_status.strip().lower()),
                    )
                )
                existing_first = (
                    existing_inc.first_seen_at
                    if existing_inc.first_seen_at.tzinfo is not None
                    else existing_inc.first_seen_at.replace(tzinfo=UTC)
                )
                existing_last = (
                    existing_inc.last_seen_at
                    if existing_inc.last_seen_at.tzinfo is not None
                    else existing_inc.last_seen_at.replace(tzinfo=UTC)
                )
                updated_last_seen = max(existing_last, now)
                repository.update(
                    Incident(
                        incident_id=incident_id,
                        first_seen_at=existing_first,
                        last_seen_at=updated_last_seen,
                        identity_keys=tuple(combined_keys),
                        current_facts=merged_facts,
                    )
                )
                if added_facts:
                    repository.add_revision(
                        IncidentRevision(
                            revision_id=f"{incident_id}-r{int(message_id):06d}",
                            incident_id=incident_id,
                            observed_at=now,
                            source_message_id=int(message_id),
                            material_facts=added_facts,
                        )
                    )
                for rule_id in dict.fromkeys(
                    (*(features.get("matched_rule_ids") or ()), *(features.get("identity_by_rule") or {}))
                ):
                    if isinstance(rule_id, str) and rule_id:
                        repository.upsert_rule_state(
                            incident_id,
                            rule_id,
                            existing_first,
                            updated_last_seen,
                            (features.get("identity_by_rule") or {}).get(rule_id, {}),
                        )
                c.execute(
                    "UPDATE observation_rule_decisions SET incident_id=? WHERE message_id=? AND incident_id IS NULL",
                    (incident_id, message_id),
                )
        elif action == "create":
            incident_id = "inc-review-" + uuid.uuid4().hex
            identities = tuple(
                dict.fromkeys(
                    value
                    for key in ("identifiers", "actors", "malware", "vendors_products", "victims")
                    for value in features.get(key, [])
                )
            )
            repository.create(
                Incident(
                    incident_id,
                    now,
                    now,
                    identities,
                    _facts_from_json(json.dumps(features.get("facts", []))),
                )
            )
            for rule_id in dict.fromkeys(
                (*features.get("matched_rule_ids", []), *features.get("identity_by_rule", {}))
            ):
                repository.upsert_rule_state(
                    incident_id,
                    rule_id,
                    now,
                    now,
                    features.get("identity_by_rule", {}).get(rule_id, {}),
                )
        if action != "ignore":
            c.execute(
                "UPDATE observations SET incident_id=? WHERE message_id=?",
                (incident_id, message_id),
            )
            c.execute(
                "INSERT OR IGNORE INTO incident_sources VALUES(?,?,?,?)",
                (
                    incident_id,
                    message_id,
                    audit.get("canonical_url"),
                    features.get("source_role", "unknown"),
                ),
            )
            c.execute(
                "INSERT INTO incident_changes(incident_id,kind,changed_at) VALUES(?,'review',?)",
                (incident_id, _now()),
            )
        c.execute(
            "INSERT INTO observation_reviews(message_id,action,reason,actor,created_at,version) VALUES(?,?,?,'local',?,?)",
            (message_id, action, reason.strip(), _now(), version),
        )
    return {"status": "reviewed", "incident_id": incident_id}


def _operation_args(kind: str, args: Any) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(args, dict):
        raise ValueError("operation arguments must be an object")
    if kind == "merge":
        canonical, merged = args.get("canonical_id"), args.get("merge_ids")
        if (
            not isinstance(canonical, str)
            or not canonical
            or not isinstance(merged, list)
            or not merged
            or not all(isinstance(i, str) and i for i in merged)
        ):
            raise ValueError("canonical_id and merge_ids are required")
        merged = list(dict.fromkeys(i for i in merged if i != canonical))
        if not merged:
            raise ValueError("select distinct incidents")
        return {"canonical_id": canonical, "merge_ids": merged}, [canonical, *merged]
    if kind == "split":
        incident, observations = args.get("incident_id"), args.get("observation_ids")
        if (
            not isinstance(incident, str)
            or not incident
            or not isinstance(observations, list)
            or not observations
            or not all(type(i) is int and i > 0 for i in observations)
        ):
            raise ValueError("incident_id and observation_ids are required")
        new_id = args.get("new_incident_id") or "inc-split-" + uuid.uuid4().hex
        if not isinstance(new_id, str) or not new_id or new_id == incident:
            raise ValueError("invalid new incident id")
        return {
            "incident_id": incident,
            "observation_ids": list(dict.fromkeys(observations)),
            "new_incident_id": new_id,
        }, [incident, new_id]
    raise ValueError("unknown operation")


def preview_operation(db: Path, kind: str, args: Any) -> dict[str, Any]:
    args, ids = _operation_args(kind, args)
    with closing(_open(db, readonly=True)) as c:
        c.execute("BEGIN")
        before = _snapshot(c, ids)
        required = ids if kind == "merge" else ids[:1]
        found = {row[0] for row in before["incidents"]}
        if not set(required) <= found:
            raise ValueError("incident not found")
        if kind == "split":
            if ids[1] in found:
                raise ValueError("new incident already exists")
            available = {row[0] for row in before["observations"]}
            chosen = set(args["observation_ids"])
            if not chosen < available:
                raise ValueError("split must select existing observations and leave some behind")
        return {
            "kind": kind,
            "args": args,
            "version": _digest([args, before]),
            "counts": {table: len(rows) for table, rows in before.items()},
            "incident_ids": ids,
            "observations": [row[0] for row in before["observations"]],
            "warning": "checkpoint/outbox unchanged; no messages will be published",
        }


def apply_operation(
    db: Path, kind: str, args: Any, *, version: str, reason: str
) -> dict[str, Any]:
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason is required")
    args, ids = _operation_args(kind, args)
    with _write(db) as c:
        before = _snapshot(c, ids)
        if _digest([args, before]) != version:
            raise ValueError("incidents changed; preview again")
        result = (
            merge_incidents(db, **args, _connection=c)
            if kind == "merge"
            else split_incident(db, **args, _connection=c)
        )
        if kind == "merge":
            for old in args["merge_ids"]:
                c.execute(
                    "INSERT OR REPLACE INTO incident_redirects VALUES(?,?)",
                    (old, args["canonical_id"]),
                )
        after = _snapshot(c, ids)
        op = uuid.uuid4().hex
        c.execute(
            "INSERT INTO incident_operations VALUES(?,?,?,?,?,?,?,?,NULL)",
            (
                op,
                kind,
                json.dumps(args),
                reason.strip(),
                "local",
                _now(),
                json.dumps(before),
                json.dumps(after),
            ),
        )
    return {**result, "operation_id": op}


def undo_operation(db: Path, operation_id: str) -> dict[str, Any]:
    with _write(db) as c:
        row = c.execute(
            "SELECT kind,args_json,before_json,after_json,undone_at FROM incident_operations WHERE operation_id=?",
            (operation_id,),
        ).fetchone()
        if not row or row[4]:
            raise ValueError("operation missing or already undone")
        args, ids = _operation_args(row[0], json.loads(row[1]))
        before, after = json.loads(row[2]), json.loads(row[3])
        if _snapshot(c, ids) != after:
            raise ValueError("affected incidents changed; manual review required")
        # Remove children first, then restore parents first. No unrelated rows or outbox are touched.
        marks = ",".join("?" for _ in ids)
        for table in reversed(_TABLES):
            where = f"incident_id IN ({marks})"
            values = ids
            if table == "incident_redirects":
                where = f"source_id IN ({marks}) OR target_id IN ({marks})"
                values = ids + ids
            del_query = f"DELETE FROM {table} WHERE {where}"  # nosec B608
            c.execute(del_query, values)
        for table in _TABLES:
            for record in before[table]:
                insert_marks = ",".join("?" for _ in record)
                ins_query = f"INSERT INTO {table} VALUES({insert_marks})"  # nosec B608
                c.execute(ins_query, record)
        c.execute(
            "UPDATE incident_operations SET undone_at=? WHERE operation_id=?",
            (_now(), operation_id),
        )
        for incident_id in ids:
            if c.execute("SELECT 1 FROM incidents WHERE incident_id=?", (incident_id,)).fetchone():
                c.execute(
                    "INSERT INTO incident_changes(incident_id,kind,changed_at) VALUES(?,'undo',?)",
                    (incident_id, _now()),
                )
    return {"status": "undone", "operation_id": operation_id}


_CANDIDATE_MSG_RE = re.compile(r"^inc-0*(\d+)(?:-promoted)?$")


def _follow_redirect_table(c: sqlite3.Connection, incident_id: str) -> str:
    seen = set()
    while incident_id not in seen:
        seen.add(incident_id)
        try:
            row = c.execute(
                "SELECT target_id FROM incident_redirects WHERE source_id=?", (incident_id,)
            ).fetchone()
        except sqlite3.OperationalError:
            return incident_id
        if row is None:
            return incident_id
        incident_id = row[0]
    raise ValueError("incident redirect cycle")


def _resolve_incident_id(c: sqlite3.Connection, incident_id: str) -> str:
    """Follow redirect links and fallback to merged observation owner when missing."""
    current = _follow_redirect_table(c, incident_id)
    if c.execute("SELECT 1 FROM incidents WHERE incident_id=?", (current,)).fetchone():
        return current
    match = _CANDIDATE_MSG_RE.match(current)
    if match:
        obs_row = c.execute(
            "SELECT incident_id FROM observations WHERE message_id=? AND incident_id IS NOT NULL",
            (int(match.group(1)),),
        ).fetchone()
        if obs_row and obs_row[0] != current:
            candidate = _follow_redirect_table(c, obs_row[0])
            if c.execute("SELECT 1 FROM incidents WHERE incident_id=?", (candidate,)).fetchone():
                return candidate
    return current


def resolve_redirect(db: Path, incident_id: str) -> str:
    with closing(_open(db, readonly=True)) as c:
        return _resolve_incident_id(c, incident_id)
