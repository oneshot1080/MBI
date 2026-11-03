"""State adapter service for manual incident operations (merge, split, detail)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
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
        rows = connection.execute(
            f"SELECT incident_id, first_seen_at, last_seen_at, identity_json, current_facts_json "
            f"FROM incidents WHERE incident_id IN ({placeholders})",
            all_ids,
        ).fetchall()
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
        connection.execute(
            f"UPDATE observations SET incident_id = ? WHERE message_id IN ({split_ph})",
            (target_new_id, *split_msg_ids),
        )

        # 6. Repoint incident_sources
        connection.execute(
            f"UPDATE incident_sources SET incident_id = ? WHERE message_id IN ({split_ph})",
            (target_new_id, *split_msg_ids),
        )

        # 7. Repoint observation_rule_decisions
        connection.execute(
            f"UPDATE observation_rule_decisions SET incident_id = ? WHERE message_id IN ({split_ph})",
            (target_new_id, *split_msg_ids),
        )

        # 8. Repoint revisions originating from split messages
        connection.execute(
            f"UPDATE incident_revisions SET incident_id = ? WHERE source_message_id IN ({split_ph})",
            (target_new_id, *split_msg_ids),
        )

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


def get_incident_detail(db_path: Path, incident_id: str) -> dict[str, Any] | None:
    """Fetch full incident detail including observations, sources, and revisions."""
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
        observations = []
        for r in obs_rows:
            audit = json.loads(r[2]) if r[2] else {}
            features = json.loads(r[3]) if r[3] else {}
            observations.append({
                "message_id": r[0],
                "decision": r[1],
                "canonical_url": audit.get("canonical_url"),
                "canonical_summary": audit.get("canonical_summary"),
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

        from mbi.domain.incident_quality import fact_history
        facts = json.loads(row[4]) if row[4] else []
        try:
            history = fact_history(facts)
        except ValueError:
            history = [{**fact, "status": "unresolved_reference"} for fact in facts]
        return {
            "incident_id": row[0],
            "first_seen_at": row[1],
            "last_seen_at": row[2],
            "identity_keys": json.loads(row[3]) if row[3] else [],
            "current_facts": json.loads(row[4]) if row[4] else [],
            "fact_history": history,
            "observations": observations,
            "revisions": revisions,
            "sources": sources,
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
        "malware", "ransomware", "trojan", "infostealer", "stealer",
        "botnet", "phishing", "virus", "spyware", "backdoor", "rootkit",
        "worm", "c2", "c&c",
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

        review_clause = (
            "AND NOT EXISTS (SELECT 1 FROM observation_reviews r WHERE r.message_id = observations.message_id)"
            if has_reviews
            else ""
        )

        rows = conn.execute(
            f"""
            SELECT message_id, features_json, audit_json
            FROM observations
            WHERE decision = 'uncertain' AND incident_id IS NULL
              {review_clause}
            ORDER BY message_id DESC
            """
        ).fetchall()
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
