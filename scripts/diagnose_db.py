#!/usr/bin/env python3
import os
import stat
import sqlite3
import tomllib
from pathlib import Path

for profile in ["mti", "sni", "x-mti-news"]:
    print(f"=== PROFILE: {profile} ===")
    rt_file = Path(f"config/profiles/{profile}/runtime.toml")
    if not rt_file.is_file():
        print("  runtime.toml not found")
        continue
    data = tomllib.loads(rt_file.read_text(encoding="utf-8"))
    db_path = Path(data.get("runtime", {}).get("database", ""))
    print(f"  db_path: {db_path}")
    if not db_path.exists():
        print(f"  EXISTS: False")
        continue
    st = db_path.stat()
    parent_st = db_path.parent.stat()
    print(f"  Parent {db_path.parent}: mode={oct(parent_st.st_mode)} uid={parent_st.st_uid} gid={parent_st.st_gid}")
    print(f"  DB {db_path}: mode={oct(st.st_mode)} uid={st.st_uid} gid={st.st_gid}")
    try:
        conn = sqlite3.connect(db_path)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        print(f"  Tables ({len(tables)}): {tables}")
        conn.execute("PRAGMA journal_mode = WAL")
        print(f"  PRAGMA journal_mode: OK")
    except Exception as e:
        print(f"  CONNECT ERROR: {type(e).__name__}: {e}")
