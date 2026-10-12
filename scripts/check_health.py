import sqlite3
import urllib.request
import json
from pathlib import Path
from datetime import datetime

def check():
    print("=== MBI SYSTEM HEALTH CHECK ===")
    
    # 1. Check Web Server API
    print("\n[1] Checking Web Server API (http://127.0.0.1:8501)...")
    try:
        with urllib.request.urlopen("http://127.0.0.1:8501/api/profiles", timeout=5) as resp:
            profiles = json.loads(resp.read().decode("utf-8"))
            print("  - Web server responding: OK")
            print(f"  - Active profiles: {[p.get('id') for p in profiles.get('profiles', [])]}")
    except Exception as e:
        print(f"  - Web server connection FAILED: {e}")

    try:
        with urllib.request.urlopen("http://127.0.0.1:8501/api/telemetry?profile_id=mti", timeout=5) as resp:
            telemetry = json.loads(resp.read().decode("utf-8"))
            print(f"  - Telemetry: {telemetry}")
    except Exception as e:
        print(f"  - Telemetry check failed: {e}")

    # 2. Check Database State
    print("\n[2] Checking Database State (data/mti/mti-state.sqlite)...")
    db_path = Path("data/mti/mti-state.sqlite")
    if not db_path.exists():
        print("  - DB does not exist!")
        return

    conn = sqlite3.connect(str(db_path))
    c = conn.cursor()

    max_msg = c.execute("SELECT MAX(message_id) FROM observations").fetchone()[0]
    print(f"  - Max message_id in observations: {max_msg}")

    recent_obs = c.execute("SELECT message_id, decision, incident_id FROM observations ORDER BY message_id DESC LIMIT 5").fetchall()
    print("  - Latest 5 observations:")
    for o in recent_obs:
        print(f"      msg {o[0]}: decision={o[1]}, incident_id={o[2]}")

    recent_inc = c.execute("SELECT incident_id, first_seen_at, last_seen_at FROM incidents ORDER BY last_seen_at DESC LIMIT 5").fetchall()
    print("  - Latest 5 incidents:")
    for inc in recent_inc:
        print(f"      {inc[0]}: last_seen={inc[2]}")

    # Check state checkpoint
    for tbl in ["state", "source_checkpoints", "sync_state"]:
        exists = c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name = ?", (tbl,)).fetchone()
        if exists:
            rows = c.execute(f"SELECT * FROM {tbl}").fetchall()
            print(f"  - Table {tbl}: {rows}")

    conn.close()

if __name__ == "__main__":
    check()
