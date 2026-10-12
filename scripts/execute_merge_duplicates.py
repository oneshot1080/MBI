import sys
import shutil
import sqlite3
import json
from pathlib import Path
from datetime import UTC, datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))

from mbi.adapters.state.incident_management import merge_incidents
from mbi.adapters.analysis.semantic_matcher import TFIDFVectorEncoder

DB_PATH = Path("data/mti/mti-state.sqlite")

MERGE_GROUPS = [
    {
        "name": "Oracle PeopleSoft CVE-2026-35273 (ShinyHunters / UNC6240 zero-day)",
        "canonical_id": "inc-069187",
        "merge_ids": ["inc-069482", "inc-069490", "inc-069499", "inc-069604"],
    },
    {
        "name": "Warlock Ransomware / ToolShell zero-day on Microsoft SharePoint",
        "canonical_id": "inc-069931",
        "merge_ids": ["inc-069983", "inc-070011", "inc-070064", "inc-070076"],
    },
    {
        "name": "wpForo Forum WordPress Plugin CVE-2026-1581 (SC backdoor)",
        "canonical_id": "inc-069902",
        "merge_ids": ["inc-069946"],
    },
    {
        "name": "CloudSyncD macOS backdoor via fake Zoom installer",
        "canonical_id": "inc-069909",
        "merge_ids": ["inc-070001"],
    },
    {
        "name": "Glow Labs / Claude Code AI agent token exposure (300+ orgs)",
        "canonical_id": "inc-069784",
        "merge_ids": ["inc-069801"],
    },
    {
        "name": "RatHat Android Banking Trojan",
        "canonical_id": "inc-069116",
        "merge_ids": ["inc-069611"],
    },
    {
        "name": "Psychedelic Stealer / RemotePanel ClickFix campaign",
        "canonical_id": "inc-069319",
        "merge_ids": ["inc-069339"],
    },
    {
        "name": "JadePuffer / Storm-3168 Microsoft Azure attack campaign",
        "canonical_id": "inc-069444",
        "merge_ids": ["inc-069567", "inc-069598", "inc-069599"],
    },
    {
        "name": "GitLab project & incoming email token exposure",
        "canonical_id": "inc-069335",
        "merge_ids": ["inc-069340"],
    },
    {
        "name": "Zammad zero-days CVE-2026-102489 & CVE-2026-102490 (DIVD breach)",
        "canonical_id": "inc-069833",
        "merge_ids": ["inc-070013"],
    },
    {
        "name": "Star Blizzard / CosmicPulse / RedFlick phishing campaign",
        "canonical_id": "inc-069697",
        "merge_ids": ["inc-069754", "inc-069787"],
    },
]

def main():
    if not DB_PATH.exists():
        print(f"Error: Database {DB_PATH} not found.")
        return

    # 1. Safety Backup
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = DB_PATH.parent / f"mti-state.sqlite.bak_merge_{timestamp}"
    print(f"1. Creating backup: {backup_path}")
    shutil.copy2(DB_PATH, backup_path)
    print("   Backup created successfully.")

    # 2. Check initial count
    conn = sqlite3.connect(DB_PATH)
    initial_count = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    print(f"\n2. Initial incidents count: {initial_count}")
    conn.close()

    # 3. Execute merges
    print("\n3. Executing incident merges...")
    results = []
    total_merged = 0
    for grp in MERGE_GROUPS:
        c_id = grp["canonical_id"]
        m_ids = grp["merge_ids"]
        name = grp["name"]
        print(f"\nMerging '{name}':")
        print(f"   Canonical: {c_id}")
        print(f"   Merging: {m_ids}")
        try:
            res = merge_incidents(DB_PATH, canonical_id=c_id, merge_ids=m_ids)
            print(f"   -> Success! Merged {len(m_ids)} incidents into {c_id}")
            results.append((grp, res))
            total_merged += len(m_ids)
        except Exception as e:
            print(f"   -> ERROR merging {c_id}: {e}")
            raise

    # 4. Refresh semantic vectors for canonical incidents
    print("\n4. Updating semantic vectors for canonical incidents...")
    encoder = TFIDFVectorEncoder()
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    for grp in MERGE_GROUPS:
        c_id = grp["canonical_id"]
        row = c.execute("SELECT identity_json, current_facts_json FROM incidents WHERE incident_id = ?", (c_id,)).fetchone()
        if row:
            idents = json.loads(row[0]) if row[0] else []
            facts = json.loads(row[1]) if row[1] else []
            text_tokens = [*idents]
            for f in facts:
                if isinstance(f, dict) and f.get("value"):
                    text_tokens.append(str(f["value"]))
            combined_text = " ".join(text_tokens).strip()
            vec = encoder.encode(combined_text)
            now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            c.execute(
                """
                INSERT INTO incident_semantic_vectors(incident_id, text_content, vector_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(incident_id) DO UPDATE SET
                    text_content = excluded.text_content,
                    vector_json = excluded.vector_json,
                    updated_at = excluded.updated_at
                """,
                (c_id, combined_text[:1000], json.dumps(vec), now_iso),
            )
            print(f"   Updated semantic vector for {c_id}")
    conn.commit()

    # 5. Integrity and foreign key verification
    print("\n5. Verifying database integrity...")
    fk_errors = c.execute("PRAGMA foreign_key_check").fetchall()
    if fk_errors:
        print(f"   WARNING: Foreign key errors detected: {fk_errors}")
    else:
        print("   Foreign key check: PASSED (0 errors).")

    integrity = c.execute("PRAGMA integrity_check").fetchall()
    print(f"   Integrity check: {integrity}")

    final_count = c.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    total_sources = c.execute("SELECT COUNT(*) FROM incident_sources").fetchone()[0]
    total_obs = c.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    total_revs = c.execute("SELECT COUNT(*) FROM incident_revisions").fetchone()[0]
    conn.close()

    print("\n==========================================")
    print("=== MERGE EXECUTION SUMMARY ===")
    print("==========================================")
    print(f"Initial incidents: {initial_count}")
    print(f"Incidents merged:  {total_merged}")
    print(f"Final incidents:    {final_count}")
    print(f"Total sources:      {total_sources}")
    print(f"Total observations: {total_obs}")
    print(f"Total revisions:    {total_revs}")
    print("==========================================")

if __name__ == "__main__":
    main()
