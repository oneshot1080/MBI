import sqlite3
from pathlib import Path

def main():
    conn = sqlite3.connect("data/mti/mti-state.sqlite")
    c = conn.cursor()
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    print("Tables in mti-state.sqlite:", tables)
    for tbl in tables:
        count = c.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        print(f"  {tbl}: {count} rows")
        if "checkpoint" in tbl or "state" in tbl:
            print("    Sample:", c.execute(f"SELECT * FROM {tbl} LIMIT 3").fetchall())
    conn.close()

if __name__ == "__main__":
    main()
