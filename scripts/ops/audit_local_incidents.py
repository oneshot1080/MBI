"""Read-only local snapshot audit. Output contains counts, never source text."""

from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def audit_database(database: Path) -> dict[str, Any]:
    if not database.is_file():
        raise ValueError("database does not exist")
    with tempfile.TemporaryDirectory() as temporary:
        snapshot = Path(temporary) / "snapshot.sqlite"
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(snapshot)) as target:
                source.backup(target)
                target.execute("BEGIN")
                rows = target.execute(
                    "SELECT message_id,decision,features_json,audit_json FROM observations"
                ).fetchall()
                stats = {
                    "observations": len(rows),
                    "missing_identity": 0,
                    "missing_facts": 0,
                    "missing_audit": 0,
                    "invalid_json": 0,
                    "multiple_candidates": 0,
                    "shadow_missing": 0,
                    "shadow_disagreements": 0,
                }
                decisions: dict[str, int] = {}
                for _, decision, raw_features, raw_audit in rows:
                    decisions[decision] = decisions.get(decision, 0) + 1
                    try:
                        features, audit = json.loads(raw_features), json.loads(raw_audit)
                        if not any(
                            features.get(k)
                            for k in (
                                "identifiers",
                                "actors",
                                "malware",
                                "victims",
                                "identity_by_rule",
                            )
                        ):
                            stats["missing_identity"] += 1
                        if not features.get("facts"):
                            stats["missing_facts"] += 1
                        if not audit.get("reason_codes"):
                            stats["missing_audit"] += 1
                        if len(audit.get("candidate_ids", [])) > 1:
                            stats["multiple_candidates"] += 1
                        shadow = audit.get("identity_shadow")
                        if not shadow:
                            stats["shadow_missing"] += 1
                        elif (
                            decision
                            in {
                                "material_update",
                                "duplicate_observation",
                                "authoritative_confirmation",
                            }
                        ) != (shadow.get("decision") == "same_incident"):
                            stats["shadow_disagreements"] += 1
                    except (ValueError, AttributeError, TypeError):
                        stats["invalid_json"] += 1
                version = target.execute("SELECT version FROM schema_metadata").fetchone()[0]
                checkpoint = target.execute("SELECT message_id FROM checkpoint").fetchone()
                outbox = dict(
                    target.execute(
                        "SELECT status,COUNT(*) FROM delivery_outbox GROUP BY status"
                    ).fetchall()
                )
                incidents = target.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    return {
        "created_at": datetime.now(UTC).isoformat(),
        "database": str(database),
        "schema": version,
        "checkpoint": checkpoint[0] if checkpoint else None,
        "incidents": incidents,
        "decisions": decisions,
        "outbox": outbox,
        "quality": stats,
        "labelled_samples": 0,
        "accuracy": None,
        "note": "Diagnostics only; false merge/split require human-labelled samples.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = audit_database(args.database)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
