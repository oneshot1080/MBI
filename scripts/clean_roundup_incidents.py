import sqlite3
import json
from pathlib import Path

def main():
    db_path = Path("data/mti/mti-state.sqlite")
    if not db_path.exists():
        print(f"Database not found: {db_path}")
        return

    conn = sqlite3.connect(str(db_path))
    c = conn.cursor()

    target_incidents = ["inc-069220", "inc-069194"]
    target_messages = [69220, 69194]

    print("=== BEFORE CLEANUP ===")
    for inc_id in target_incidents:
        row = c.execute("SELECT incident_id, identity_json FROM incidents WHERE incident_id = ?", (inc_id,)).fetchone()
        print(f"Incident {inc_id}: {row}")

    for msg_id in target_messages:
        row = c.execute("SELECT message_id, incident_id, decision FROM observations WHERE message_id = ?", (msg_id,)).fetchone()
        print(f"Observation msg {msg_id}: {row}")

    print("\nCleaning up...")

    # 1. Delete from incidents
    for inc_id in target_incidents:
        c.execute("DELETE FROM incidents WHERE incident_id = ?", (inc_id,))
        c.execute("DELETE FROM incident_sources WHERE incident_id = ?", (inc_id,))
        c.execute("DELETE FROM incident_identities WHERE incident_id = ?", (inc_id,))
        c.execute("DELETE FROM incident_rule_state WHERE incident_id = ?", (inc_id,))
        c.execute("DELETE FROM incident_revisions WHERE incident_id = ?", (inc_id,))
        print(f"Deleted incident cascades for {inc_id}")

    # Check for semantic vectors table if exists
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    if "incident_semantic_vectors" in tables:
        for inc_id in target_incidents:
            c.execute("DELETE FROM incident_semantic_vectors WHERE incident_id = ?", (inc_id,))
            print(f"Deleted incident_semantic_vectors for {inc_id}")

    # 2. Update observations
    for msg_id in target_messages:
        c.execute("""
            UPDATE observations 
            SET incident_id = NULL, 
                decision = 'excluded',
                audit_json = json_set(audit_json, '$.decision_kind', 'excluded', '$.reason_codes', json('[\"aggregate_roundup_report\"]'))
            WHERE message_id = ?
        """, (msg_id,))
        print(f"Updated observation for msg {msg_id} -> excluded")

    # 3. Update or delete observation_rule_decisions
    for msg_id in target_messages:
        c.execute("""
            UPDATE observation_rule_decisions
            SET incident_id = NULL,
                decision_kind = 'excluded',
                reason_codes_json = '[\"aggregate_roundup_report\"]'
            WHERE message_id = ?
        """, (msg_id,))
        print(f"Updated observation_rule_decisions for msg {msg_id}")

    conn.commit()

    print("\n=== AFTER CLEANUP ===")
    for inc_id in target_incidents:
        count = c.execute("SELECT COUNT(*) FROM incidents WHERE incident_id = ?", (inc_id,)).fetchone()[0]
        print(f"Incident {inc_id} count in incidents table: {count}")

    for msg_id in target_messages:
        row = c.execute("SELECT message_id, incident_id, decision FROM observations WHERE message_id = ?", (msg_id,)).fetchone()
        print(f"Observation msg {msg_id}: {row}")

    conn.close()
    print("Done!")

if __name__ == "__main__":
    main()
