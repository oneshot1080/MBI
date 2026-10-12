import sqlite3
import urllib.request
import json
from pathlib import Path

def main():
    print("=== LATEST INCIDENTS CHECK ===")
    conn = sqlite3.connect("data/mti/mti-state.sqlite")
    c = conn.cursor()
    
    rows = c.execute("""
        SELECT incident_id, first_seen_at, last_seen_at, identity_json 
        FROM incidents 
        ORDER BY last_seen_at DESC 
        LIMIT 10
    """).fetchall()
    
    for r in rows:
        inc_id, first_seen, last_seen, ident = r
        idents = json.loads(ident)
        # get sources
        sources = c.execute("SELECT message_id FROM incident_sources WHERE incident_id = ?", (inc_id,)).fetchall()
        src_ids = [s[0] for s in sources]
        print(f"[{inc_id}] last_seen={last_seen} msgs={src_ids}")
        print(f"    identities: {idents}")

    conn.close()

if __name__ == "__main__":
    main()
