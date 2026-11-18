"""Unit tests for incident feed and rules manager libraries."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from ui._lib.incident_feed import _derive_quick_summary, format_source_url, load_incident_cards
from ui._lib.rules_manager import (
    RuleValidationError,
    add_catalog,
    add_catalog_item,
    add_rule,
    delete_catalog,
    delete_rule,
    get_catalogs,
    get_priorities,
    get_rule_by_id,
    get_rules,
    load_rules_doc,
    serialize_rules,
    toggle_rule,
    update_catalog,
    update_rule,
)


def test_format_source_url() -> None:
    # 1. Canonical URL takes precedence
    assert (
        format_source_url("test_channel", 123, "https://custom.org/item/1")
        == "https://custom.org/item/1"
    )

    # 2. Public channel with username
    assert format_source_url("@my_cyber_alerts", 456) == "https://t.me/my_cyber_alerts/456"
    assert format_source_url("my_cyber_alerts", 456) == "https://t.me/my_cyber_alerts/456"

    # 3. Private channel with -100 prefix
    assert format_source_url("-1001234567890", 789) == "https://t.me/c/1234567890/789"

    # 4. Channel with only digits
    assert format_source_url("1234567890", 789) == "https://t.me/c/1234567890/789"

    # 5. Full URL base
    assert format_source_url("https://t.me/my_channel", 100) == "https://t.me/my_channel/100"

    # 6. Missing or empty
    assert format_source_url(None, 123) is None
    assert format_source_url("channel", None) is None
    assert format_source_url("", 123) is None


def test_quick_summary_rejects_fragment_and_uses_complete_fallback() -> None:
    summary = _derive_quick_summary(
        "rce-lpe-vulnerability",
        [{"type": "summary", "value": "Khai thác CVE-2026-81578 và CVE-2026-82078"}],
        "Nhóm tấn công nghi nói tiếng Nga",
        ["395 tổ chức ở 48 quốc gia"],
        ["CVE-2026-81578", "CVE-2026-82078"],
        ["PaperCut NG", "PaperCut MF"],
    )

    assert summary == (
        "Nhóm tấn công nghi nói tiếng Nga đã khai thác các lỗ hổng "
        "CVE-2026-81578 và CVE-2026-82078 trên PaperCut NG và PaperCut MF "
        "nhằm vào 395 tổ chức ở 48 quốc gia."
    )


def test_load_incident_cards_missing_db(tmp_path: Path) -> None:
    non_existent = tmp_path / "missing.sqlite"
    cards = load_incident_cards(non_existent)
    assert cards == []


def test_load_incident_cards_with_database(tmp_path: Path) -> None:
    db_path = tmp_path / "test-state.sqlite"
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE incidents(
            incident_id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            identity_json TEXT NOT NULL,
            current_facts_json TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE observations(
            message_id INTEGER PRIMARY KEY,
            incident_id TEXT,
            features_json TEXT NOT NULL,
            decision TEXT NOT NULL,
            audit_json TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE incident_revisions(
            revision_id TEXT PRIMARY KEY,
            incident_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            material_facts_json TEXT NOT NULL,
            source_message_id INTEGER NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE incident_sources(
            incident_id TEXT NOT NULL,
            message_id INTEGER NOT NULL,
            canonical_url TEXT,
            source_role TEXT NOT NULL,
            PRIMARY KEY(incident_id, message_id)
        )
        """
    )

    facts = [
        {
            "type": "threat_actor",
            "value": "APT29",
            "claim_status": "stated",
            "evidence": ["reported by CERT"],
        },
        {
            "type": "cve",
            "value": "CVE-2026-1234",
            "claim_status": "stated",
            "evidence": ["CVSS: 9.8"],
        },
        {
            "type": "product",
            "value": "Exchange Server",
            "claim_status": "stated",
            "evidence": ["Exchange RCE"],
        },
        {
            "type": "target",
            "value": "Financial Institutions",
            "claim_status": "stated",
            "evidence": ["banks"],
        },
    ]

    cur.execute(
        """
        INSERT INTO incidents(incident_id, event_type, first_seen_at, last_seen_at, identity_json, current_facts_json)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "inc-2026-001",
            "vulnerability-rce",
            "2026-09-01T10:00:00Z",
            "2026-09-02T15:30:00Z",
            json.dumps(["APT29", "CVE-2026-1234"]),
            json.dumps(facts),
        ),
    )

    cur.execute(
        """
        INSERT INTO observations(message_id, incident_id, features_json, decision, audit_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (999, "inc-2026-001", "{}", "new_incident", json.dumps({
            "canonical_summary": "APT29 đã khai thác CVE-2026-1234 trên Exchange Server."
        })),
    )

    cur.execute(
        """
        INSERT INTO incident_sources(incident_id, message_id, canonical_url, source_role)
        VALUES (?, ?, ?, ?)
        """,
        ("inc-2026-001", 999, None, "telegram"),
    )

    conn.commit()
    conn.close()

    cards = load_incident_cards(db_path, source_channel="@cyber_sec_channel")
    assert len(cards) == 1
    card = cards[0]
    assert card.incident_id == "inc-2026-001"
    assert card.matched_rules == ()
    assert card.severity == "UNKNOWN"
    assert card.threat_actor == "APT29"
    assert "CVE-2026-1234" in card.cves
    assert "Exchange Server" in card.affected_products
    assert "Financial Institutions" in card.targets
    assert card.source_message_id == 999
    assert card.source_url == "https://t.me/cyber_sec_channel/999"
    assert (
        load_incident_cards(db_path, source_channel="-1001640733377")[0].source_url
        == "https://t.me/c/1640733377/999"
    )
    assert card.summary == "APT29 đã khai thác CVE-2026-1234 trên Exchange Server."


def test_load_incident_cards_sorted_by_severity(tmp_path: Path) -> None:
    db_path = tmp_path / "test-severity-order.sqlite"
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE incidents(
            incident_id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            identity_json TEXT NOT NULL,
            current_facts_json TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE observations(
            message_id INTEGER PRIMARY KEY,
            incident_id TEXT,
            features_json TEXT NOT NULL,
            decision TEXT NOT NULL,
            audit_json TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE incident_revisions(
            revision_id TEXT PRIMARY KEY,
            incident_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            material_facts_json TEXT NOT NULL,
            source_message_id INTEGER NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE incident_sources(
            incident_id TEXT NOT NULL,
            message_id INTEGER NOT NULL,
            canonical_url TEXT,
            source_role TEXT NOT NULL,
            PRIMARY KEY(incident_id, message_id)
        )
        """
    )

    # Insert 3 incidents: MEDIUM (newest), CRITICAL (oldest), HIGH (middle)
    cur.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?)",
        ("inc-med", "general_note", "2026-09-03T10:00:00Z", "2026-09-03T10:00:00Z", "[]", "[]"),
    )
    cur.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?)",
        (
            "inc-crit",
            "vulnerability_rce",
            "2026-09-01T10:00:00Z",
            "2026-09-01T10:00:00Z",
            "[]",
            "[]",
        ),
    )
    cur.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?)",
        (
            "inc-high",
            "malware_campaign",
            "2026-09-02T10:00:00Z",
            "2026-09-02T10:00:00Z",
            "[]",
            "[]",
        ),
    )
    conn.commit()
    conn.close()

    cards = load_incident_cards(db_path)
    assert [c.severity for c in cards] == ["UNKNOWN", "UNKNOWN", "UNKNOWN"]
    assert [c.incident_id for c in cards] == ["inc-med", "inc-high", "inc-crit"]


def test_legacy_incident_never_uses_stored_priority_without_rule_trace(tmp_path: Path) -> None:
    db_path = tmp_path / "test-stored-priority.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE incidents(incident_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, identity_json TEXT NOT NULL, current_facts_json TEXT NOT NULL);
        CREATE TABLE observations(message_id INTEGER PRIMARY KEY, incident_id TEXT, features_json TEXT NOT NULL, decision TEXT NOT NULL, audit_json TEXT NOT NULL);
        CREATE TABLE incident_revisions(revision_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL, observed_at TEXT NOT NULL, material_facts_json TEXT NOT NULL, source_message_id INTEGER NOT NULL);
        CREATE TABLE incident_sources(incident_id TEXT NOT NULL, message_id INTEGER NOT NULL, canonical_url TEXT, source_role TEXT NOT NULL, PRIMARY KEY(incident_id, message_id));
        """
    )
    conn.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?)",
        ("inc-rule", "general_note", "2026-09-03T10:00:00Z", "2026-09-03T10:00:00Z", "[]", "[]"),
    )
    conn.execute(
        "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
        (1, "inc-rule", json.dumps({"priority": "critical"}), "new_incident", "{}"),
    )
    conn.commit()
    conn.close()

    card = load_incident_cards(db_path, profile_id="sni")[0]
    assert card.severity == "UNKNOWN"
    assert card.legacy_rule_trace_missing is True


def test_incident_uses_current_rule_priority_when_legacy_data_lacks_priority(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "test-incomplete-policy-snapshot.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE incidents(incident_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, identity_json TEXT NOT NULL, current_facts_json TEXT NOT NULL);
        CREATE TABLE observations(message_id INTEGER PRIMARY KEY, incident_id TEXT, features_json TEXT NOT NULL, decision TEXT NOT NULL, audit_json TEXT NOT NULL);
        CREATE TABLE incident_revisions(revision_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL, observed_at TEXT NOT NULL, material_facts_json TEXT NOT NULL, source_message_id INTEGER NOT NULL);
        CREATE TABLE incident_sources(incident_id TEXT NOT NULL, message_id INTEGER NOT NULL, canonical_url TEXT, source_role TEXT NOT NULL, PRIMARY KEY(incident_id, message_id));
        CREATE TABLE rule_policy_snapshots(policy_hash TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
        CREATE TABLE observation_rule_decisions(message_id INTEGER NOT NULL, rule_id TEXT NOT NULL, incident_id TEXT, policy_hash TEXT NOT NULL, decision_kind TEXT NOT NULL, reason_codes_json TEXT NOT NULL, PRIMARY KEY(message_id, rule_id));
        """
    )
    conn.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?)",
        ("inc-incomplete", "general_note", "2026-09-03T10:00:00Z", "2026-09-03T10:00:00Z", "[]", "[]"),
    )
    conn.execute(
        "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
        (1, "inc-incomplete", "{}", "new_incident", "{}"),
    )
    conn.execute(
        "INSERT INTO rule_policy_snapshots VALUES (?, ?)",
        ("old", json.dumps({"rules": [{"id": "rce-lpe-vulnerability"}]})),
    )
    conn.execute(
        "INSERT INTO observation_rule_decisions VALUES (?, ?, ?, ?, ?, ?)",
        (1, "rce-lpe-vulnerability", "inc-incomplete", "old", "new_incident", "[]"),
    )
    conn.commit()
    conn.close()

    card = load_incident_cards(db_path)[0]

    assert card.matched_rules[0]["id"] == "rce-lpe-vulnerability"
    assert card.severity == "CRITICAL"
    assert card.legacy_rule_trace_missing is False


def test_sni_card_does_not_render_reporter_as_target(tmp_path: Path) -> None:
    db_path = tmp_path / "test-sni-reporter-target.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE incidents(incident_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, identity_json TEXT NOT NULL, current_facts_json TEXT NOT NULL);
        CREATE TABLE observations(message_id INTEGER PRIMARY KEY, incident_id TEXT, features_json TEXT NOT NULL, decision TEXT NOT NULL, audit_json TEXT NOT NULL);
        CREATE TABLE incident_revisions(revision_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL, observed_at TEXT NOT NULL, material_facts_json TEXT NOT NULL, source_message_id INTEGER NOT NULL);
        CREATE TABLE incident_sources(incident_id TEXT NOT NULL, message_id INTEGER NOT NULL, canonical_url TEXT, source_role TEXT NOT NULL, PRIMARY KEY(incident_id, message_id));
        """
    )
    conn.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?)",
        ("inc-sni-rep", "general_note", "2026-09-03T10:00:00Z", "2026-09-03T10:00:00Z", "[]", "[]"),
    )
    features_payload = {
        "profile_data": {"service": "MB Bank App", "reporter": "Google Play"},
        "vendors_products": ["cả câu phản ánh"],
        "victims": ["người dùng Google Play"],
    }
    conn.execute(
        "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
        (1, "inc-sni-rep", json.dumps(features_payload), "new_incident", "{}"),
    )
    conn.commit()
    conn.close()

    card = load_incident_cards(db_path, profile_id="sni")[0]
    assert card.affected_products == ("MB Bank App",)
    assert "người dùng Google Play" not in card.targets


def test_load_incident_cards_extracts_cves_and_products_from_features_and_text(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "test-cve-extract.sqlite"
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE incidents(
            incident_id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            identity_json TEXT NOT NULL,
            current_facts_json TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE observations(
            message_id INTEGER PRIMARY KEY,
            incident_id TEXT,
            features_json TEXT NOT NULL,
            decision TEXT NOT NULL,
            audit_json TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE incident_revisions(
            revision_id TEXT PRIMARY KEY,
            incident_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            material_facts_json TEXT NOT NULL,
            source_message_id INTEGER NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE incident_sources(
            incident_id TEXT NOT NULL,
            message_id INTEGER NOT NULL,
            canonical_url TEXT,
            source_role TEXT NOT NULL,
            PRIMARY KEY(incident_id, message_id)
        )
        """
    )

    cur.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?)",
        (
            "inc-cve-1",
            "vulnerability",
            "2026-09-05T10:00:00Z",
            "2026-09-05T10:00:00Z",
            json.dumps(["CVE-2024-38077"]),
            json.dumps(
                [
                    {
                        "type": "vulnerability_description",
                        "value": "Phát hiện lỗ hổng nghiêm trọng CVE-2024-38077 cho phép RCE",
                        "claim_status": "confirmed",
                        "evidence": ["Khai thác CVE-2024-38077 trong Windows RDP"],
                    },
                    {
                        "type": "affected_product",
                        "value": "Windows Server 2022",
                        "claim_status": "confirmed",
                        "evidence": ["Windows Server 2022 affected"],
                    },
                ]
            ),
        ),
    )

    cur.execute(
        "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
        (
            5001,
            "inc-cve-1",
            json.dumps(
                {
                    "identifiers": ["CVE-2024-38077"],
                    "vendors_products": ["Windows Remote Desktop Gateway"],
                    "actors": ["Storm-0501"],
                    "victims": ["Enterprise Networks"],
                }
            ),
            "new_incident",
            "{}",
        ),
    )

    conn.commit()
    conn.close()

    cards = load_incident_cards(db_path)
    assert len(cards) == 1
    card = cards[0]
    assert "CVE-2024-38077" in card.cves
    assert (
        "Windows Remote Desktop Gateway" in card.affected_products
        or "Windows Server 2022" in card.affected_products
    )
    assert card.threat_actor == "Storm-0501"


def test_rules_manager_crud() -> None:
    sample_toml = """
[rules]
[rules.priorities]
critical = 100
high = 80
medium = 50
low = 20

[rules.catalogs]
popular_products = ["Windows", "Linux"]

[[rules.entries]]
id = "rule-1"
enabled = true
priority = "high"
description = "Test rule 1"
[rules.entries.criteria]
cvss_min = 7.0
"""

    doc = load_rules_doc(sample_toml)
    assert len(get_rules(doc)) == 1
    assert get_priorities(doc) == ["critical", "high", "medium", "low"]
    assert "popular_products" in get_catalogs(doc)

    # 1. Add rule
    doc2 = add_rule(
        doc,
        rule_id="rule-2",
        priority="critical",
        description="Banking malware test",
        enabled=True,
        criteria={"cvss_min": 9.0, "impact_terms": ["rce", "stealer"]},
    )
    assert len(get_rules(doc2)) == 2
    r2 = get_rule_by_id(doc2, "rule-2")
    assert r2 is not None
    assert r2["priority"] == "critical"
    assert r2["criteria"]["impact_terms"] == ["rce", "stealer"]

    # Duplicate ID check
    with pytest.raises(RuleValidationError):
        add_rule(doc2, "rule-2", "high", "desc")

    # Invalid priority check
    with pytest.raises(RuleValidationError):
        add_rule(doc2, "rule-3", "unknown_priority", "desc")

    # 2. Toggle rule
    doc3 = toggle_rule(doc2, "rule-2", False)
    assert get_rule_by_id(doc3, "rule-2")["enabled"] is False

    # 3. Update rule
    doc4 = update_rule(doc3, "rule-1", priority="critical", description="Updated desc")
    r1_updated = get_rule_by_id(doc4, "rule-1")
    assert r1_updated["priority"] == "critical"
    assert r1_updated["description"] == "Updated desc"

    # 4. Delete rule
    doc5 = delete_rule(doc4, "rule-1")
    assert len(get_rules(doc5)) == 1
    assert get_rule_by_id(doc5, "rule-1") is None

    # 5. Serialize and round-trip
    serialized = serialize_rules(doc5)
    doc_reloaded = load_rules_doc(serialized)
    assert len(get_rules(doc_reloaded)) == 1
    assert get_rule_by_id(doc_reloaded, "rule-2")["priority"] == "critical"


def test_rules_manager_catalog_crud() -> None:
    sample_toml = """
[rules]
[rules.catalogs]
technology_vendors = ["Microsoft", "Oracle"]
"""
    doc = load_rules_doc(sample_toml)
    catalogs = get_catalogs(doc)
    assert catalogs["technology_vendors"] == ["Microsoft", "Oracle"]

    # Add new item
    doc2 = add_catalog_item(doc, "technology_vendors", "Cisco")
    assert "Cisco" in get_catalogs(doc2)["technology_vendors"]

    # Duplicate add is idempotent
    doc3 = add_catalog_item(doc2, "technology_vendors", "Cisco")
    assert get_catalogs(doc3)["technology_vendors"] == ["Microsoft", "Oracle", "Cisco"]

    # Update whole catalog
    doc4 = update_catalog(doc3, "technology_vendors", ["Google", "Amazon"])
    assert get_catalogs(doc4)["technology_vendors"] == ["Google", "Amazon"]

    # Add to brand new catalog via add_catalog_item
    doc5 = add_catalog_item(doc4, "banking_services", "Internet Banking")
    assert get_catalogs(doc5)["banking_services"] == ["Internet Banking"]

    # Explicit add_catalog
    doc6 = add_catalog(doc5, "cloud_providers", ["AWS", "GCP"])
    assert get_catalogs(doc6)["cloud_providers"] == ["AWS", "GCP"]

    # add_catalog duplicate error
    with pytest.raises(RuleValidationError, match="already exists"):
        add_catalog(doc6, "cloud_providers", ["Azure"])

    # add_catalog invalid identifier
    with pytest.raises(RuleValidationError, match="can only contain"):
        add_catalog(doc6, "invalid name with spaces!")

    # Rename catalog via update_catalog
    doc7 = update_catalog(doc6, "cloud_providers", ["AWS", "GCP", "Azure"], new_name="major_clouds")
    assert "cloud_providers" not in get_catalogs(doc7)
    assert get_catalogs(doc7)["major_clouds"] == ["AWS", "GCP", "Azure"]

    # Rename to existing catalog raises error
    with pytest.raises(RuleValidationError, match="already exists"):
        update_catalog(doc7, "major_clouds", ["item"], new_name="technology_vendors")

    # Delete catalog
    doc8 = delete_catalog(doc7, "major_clouds")
    assert "major_clouds" not in get_catalogs(doc8)

    # Delete non-existent catalog
    with pytest.raises(RuleValidationError, match="not found"):
        delete_catalog(doc8, "major_clouds")

    # Validation errors
    with pytest.raises(RuleValidationError):
        add_catalog_item(doc8, "banking_services", "  ")

    with pytest.raises(RuleValidationError):
        update_catalog(doc8, "", ["Item"])


def test_sni_profile_database_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify SNI profile never falls back to MTI operational database."""
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    monkeypatch.setenv("MTI_STATE_DIR", str(state_dir))

    # Create MTI database with an incident
    mti_db = state_dir / "mti-state.sqlite"
    conn_mti = sqlite3.connect(mti_db)
    cur_mti = conn_mti.cursor()
    cur_mti.execute(
        """
        CREATE TABLE incidents(
            incident_id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            identity_json TEXT NOT NULL,
            current_facts_json TEXT NOT NULL
        )
        """
    )
    cur_mti.execute(
        """
        CREATE TABLE observations(
            message_id INTEGER PRIMARY KEY,
            incident_id TEXT,
            features_json TEXT NOT NULL,
            decision TEXT NOT NULL,
            audit_json TEXT NOT NULL
        )
        """
    )
    cur_mti.execute(
        """
        CREATE TABLE incident_revisions(
            revision_id TEXT PRIMARY KEY,
            incident_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            material_facts_json TEXT NOT NULL,
            source_message_id INTEGER NOT NULL
        )
        """
    )
    cur_mti.execute(
        """
        CREATE TABLE incident_sources(
            incident_id TEXT NOT NULL,
            message_id INTEGER NOT NULL,
            canonical_url TEXT,
            source_role TEXT NOT NULL,
            PRIMARY KEY(incident_id, message_id)
        )
        """
    )
    cur_mti.execute(
        """
        CREATE TABLE checkpoint(
            singleton INTEGER PRIMARY KEY,
            message_id INTEGER,
            updated_at TEXT
        )
        """
    )
    cur_mti.execute("INSERT INTO checkpoint VALUES (1, 9999, '2026-09-05T12:00:00Z')")
    cur_mti.execute(
        "INSERT INTO incidents VALUES ('inc-mti-1', 'attack', '2026-09-05T10:00:00Z', '2026-09-05T10:00:00Z', '[]', '[]')"
    )
    conn_mti.commit()
    conn_mti.close()

    # 1. When SNI db does not exist, SNI MUST NOT see MTI's incident
    cards_sni = load_incident_cards(profile_id="sni")
    assert cards_sni == []

    # 2. Telemetry for SNI MUST NOT see MTI's checkpoint or incident count
    from ui._lib.incident_feed import get_source_and_vendor_status

    tele_sni = get_source_and_vendor_status(profile_id="sni")
    assert tele_sni["total_incidents"] == 0
    assert tele_sni["source_checkpoint"] == "None"

    # 3. Now create SNI database in state_dir / 'sni' / 'sni-state.sqlite'
    sni_dir = state_dir / "sni"
    sni_dir.mkdir()
    sni_db = sni_dir / "sni-state.sqlite"
    conn_sni = sqlite3.connect(sni_db)
    cur_sni = conn_sni.cursor()
    cur_sni.execute(
        """
        CREATE TABLE incidents(
            incident_id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            identity_json TEXT NOT NULL,
            current_facts_json TEXT NOT NULL
        )
        """
    )
    cur_sni.execute(
        """
        CREATE TABLE observations(
            message_id INTEGER PRIMARY KEY,
            incident_id TEXT,
            features_json TEXT NOT NULL,
            decision TEXT NOT NULL,
            audit_json TEXT NOT NULL
        )
        """
    )
    cur_sni.execute(
        """
        CREATE TABLE incident_revisions(
            revision_id TEXT PRIMARY KEY,
            incident_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            material_facts_json TEXT NOT NULL,
            source_message_id INTEGER NOT NULL
        )
        """
    )
    cur_sni.execute(
        """
        CREATE TABLE incident_sources(
            incident_id TEXT NOT NULL,
            message_id INTEGER NOT NULL,
            canonical_url TEXT,
            source_role TEXT NOT NULL,
            PRIMARY KEY(incident_id, message_id)
        )
        """
    )
    cur_sni.execute(
        """
        CREATE TABLE checkpoint(
            singleton INTEGER PRIMARY KEY,
            message_id INTEGER,
            updated_at TEXT
        )
        """
    )
    cur_sni.execute("INSERT INTO checkpoint VALUES (1, 12345, '2026-09-05T15:00:00Z')")
    cur_sni.execute(
        "INSERT INTO incidents VALUES ('inc-sni-1', 'generic', '2026-09-05T14:00:00Z', '2026-09-05T14:00:00Z', '[]', '[{\"type\": \"banking_service\", \"value\": \"App MBBank\"}]')"
    )
    conn_sni.commit()
    conn_sni.close()

    # Now SNI should see its own incident and checkpoint, NOT MTI's
    cards_sni_after = load_incident_cards(profile_id="sni")
    assert len(cards_sni_after) == 1
    assert cards_sni_after[0].incident_id == "inc-sni-1"
    assert cards_sni_after[0].summary is not None
    assert "an toàn thông tin" not in cards_sni_after[0].summary
    assert "tấn công mạng" not in cards_sni_after[0].summary
    assert "bảo mật" not in cards_sni_after[0].summary
    assert "App MBBank" in cards_sni_after[0].summary

    tele_sni_after = get_source_and_vendor_status(profile_id="sni")
    assert tele_sni_after["total_incidents"] == 1
    assert tele_sni_after["source_checkpoint"] == "12345"


def test_sni_fallback_summary_domain_wording() -> None:
    """Verify fallback summary uses CSKH / service quality phrasing for SNI."""
    from ui._lib.incident_feed import _build_fallback_summary

    # 1. SNI with product and target
    s1 = _build_fallback_summary(
        "error",
        threat_actor=None,
        targets=["lỗi chuyển tiền 247"],
        cves=[],
        products=["App MBBank"],
        is_sni=True,
    )
    assert "App MBBank" in s1
    assert "lỗi chuyển tiền 247" in s1
    assert "an toàn thông tin" not in s1
    assert "bảo mật" not in s1

    # 2. SNI with only product
    s2 = _build_fallback_summary(
        "slowdown",
        threat_actor=None,
        targets=[],
        cves=[],
        products=["VietQR"],
        is_sni=True,
    )
    assert "VietQR" in s2
    assert "sự cố hoặc phản ánh gián đoạn" in s2
    assert "tấn công" not in s2

    # 3. SNI generic fallback
    s3 = _build_fallback_summary(
        "generic",
        threat_actor=None,
        targets=[],
        cves=[],
        products=[],
        is_sni=True,
    )
    assert "chất lượng dịch vụ MB Bank" in s3
    assert "an toàn thông tin" not in s3


def test_profiles_and_reports_isolation(tmp_path: Path) -> None:
    """Verify profiles_manager and reports_manager isolate paths between profiles."""
    from ui._lib.profiles_manager import _inspect_checkpoint_metrics
    from ui._lib.reports_manager import _resolve_database_path, _resolve_reports_dir

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    # Only MTI db exists
    mti_db = state_dir / "mti-state.sqlite"
    mti_db.touch()

    # SNI should NOT resolve to mti-state.sqlite
    sni_db = _resolve_database_path(profile_id="sni")
    # Even if default fallback path is returned when nonexistent, candidate check doesn't choose mti-state.sqlite
    assert sni_db.name in ("state.sqlite", "sni-state.sqlite")
    assert "sni" in str(sni_db)

    # Checkpoint inspection for SNI when SNI db doesn't exist should return Chưa có
    chk, chk_time = _inspect_checkpoint_metrics("sni", state_dir)
    assert chk == "Chưa có"
    assert chk_time == "None"

    # Reports dir for SNI should be sni/reports
    sni_reports = _resolve_reports_dir(profile_id="sni")
    assert "sni" in str(sni_reports)


def test_rule_save_rejects_unknown_identity_key() -> None:
    content = """
    [rules.priorities]
    critical = 100
    [[rules.entries]]
    id = "service-outage-critical"
    enabled = true
    priority = "critical"
    description = "test"
    [rules.entries.dedup]
    enabled = false
    ttl_hours = "unlimited"
    identity_fields = []
    material_fact_types = []
    authoritative_sources = []
    """
    data = load_rules_doc(content)
    with pytest.raises(RuleValidationError, match="identity field"):
        update_rule(
            data,
            "service-outage-critical",
            dedup={"enabled": True, "identity_fields": ["not_a_profile_field"]},
            allowed_fields={"service", "symptom", "scope"},
        )


def test_incident_card_supports_actor_and_malware_together() -> None:
    from ui._lib.incident_feed import _build_fallback_summary, _extract_incident_entities

    facts = [
        {"type": "malware_attack", "value": "N0n ransomware tấn công AFRICA-TECH", "evidence": []},
    ]
    features = [
        {
            "actors": ["N0n"],
            "malware": ["N0n ransomware"],
            "victims": ["AFRICA-TECH"],
            "facts": [],
        }
    ]
    threat_actor, targets, cves, products, evidence, malware = _extract_incident_entities(
        facts=facts,
        identity_keys=["N0n", "N0n ransomware"],
        features_list=features,
    )
    assert threat_actor == "N0n"
    assert "N0n ransomware" in malware
    assert "AFRICA-TECH" in targets

    summary = _build_fallback_summary(
        "novel-malware",
        threat_actor=threat_actor,
        targets=targets,
        cves=cves,
        products=products,
        malware=malware,
    )
    assert "Nhóm N0n" in summary
    assert "mã độc N0n ransomware" in summary
    assert "nhằm vào AFRICA-TECH" in summary


def test_incident_card_malware_only_clears_actor() -> None:
    from ui._lib.incident_feed import _build_fallback_summary, _extract_incident_entities

    facts = [
        {"type": "malware_behavior", "value": "MovieReaper lây nhiễm qua torrent", "evidence": []},
    ]
    features = [
        {
            "actors": [],
            "malware": ["MovieReaper"],
            "victims": ["người dùng torrent"],
            "facts": [],
            "identity_by_rule": {"novel-malware": {"malware": "MovieReaper"}},
        }
    ]
    threat_actor, targets, cves, products, evidence, malware = _extract_incident_entities(
        facts=facts,
        identity_keys=["MovieReaper"],
        features_list=features,
    )
    assert threat_actor is None
    assert malware == ["MovieReaper"]
    assert "người dùng torrent" in targets

    summary = _build_fallback_summary(
        "novel-malware",
        threat_actor=threat_actor,
        targets=targets,
        cves=cves,
        products=products,
        malware=malware,
    )
    assert "Phát hiện dòng mã độc mới MovieReaper" in summary
    assert "nhằm vào người dùng torrent" in summary


def test_quick_summary_prefers_complete_cti_statement_over_dangling_fragment() -> None:
    from ui._lib.incident_feed import _derive_quick_summary

    facts = [
        {"type": "malware_behavior", "value": "Duy trì truy cập lâu dài và hỗ trợ hoạt động tiếp theo"},
        {"type": "malware_detection", "value": "NeedyMantis là malware hậu xâm nhập dạng mô-đun được dùng trong các cuộc tấn công có chủ đích"},
    ]
    summary = _derive_quick_summary(
        rule_label="novel-malware",
        facts=facts,
        threat_actor="Storm-3069",
        targets=["tổ chức mục tiêu"],
        cves=[],
        products=[],
        malware=["NeedyMantis"],
    )
    assert summary == "NeedyMantis là malware hậu xâm nhập dạng mô-đun được dùng trong các cuộc tấn công có chủ đích."



def test_quick_summary_prefers_informative_root_cause_over_vague_consequence() -> None:
    from ui._lib.incident_feed import _derive_quick_summary

    facts = [
        {
            "type": "impact",
            "value": "Chiếm quyền điều khiển phiên làm việc và mở rộng tấn công sang hệ thống quản trị",
            "evidence": ["Sự cố có thể dẫn đến chiếm quyền điều khiển phiên làm việc và mở rộng tấn công sang hệ thống quản trị."]
        },
        {
            "type": "vulnerability",
            "value": "TeamViewer client có lỗ hổng nghiêm trọng gây memory corruption và thực thi mã tùy ý",
            "evidence": ["TeamViewer client có lỗ hổng nghiêm trọng cho phép máy từ xa đã bị xâm nhập gây memory corruption và thực thi mã tùy ý trên thiết bị quản trị viên."]
        }
    ]
    summary = _derive_quick_summary(
        rule_label="rce-lpe-vulnerability",
        facts=facts,
        threat_actor=None,
        targets=[],
        cves=[],
        products=["TeamViewer; TeamViewer client"],
        malware=[],
    )
    assert summary == "TeamViewer client có lỗ hổng nghiêm trọng cho phép máy từ xa đã bị xâm nhập gây memory corruption và thực thi mã tùy ý trên thiết bị quản trị viên."


def test_combine_incident_summaries_preserves_root_context_when_update_is_brief() -> None:
    from mbi.domain.incident_summary import extract_llm_summary

    features_desc = [
        {
            "summary": "CISA vừa bổ sung lỗ hổng này vào danh mục KEV và yêu cầu vá khẩn cấp.",
            "identifiers": ["CVE-2026-4444"],
            "vendors_products": ["Fortinet; FortiOS"],
        },
        {
            "summary": "Lỗ hổng thực thi mã từ xa CVE-2026-4444 trên Fortinet FortiOS cho phép tin tặc chiếm quyền điều khiển thiết bị qua gói tin đặc biệt.",
            "identifiers": ["CVE-2026-4444"],
            "vendors_products": ["Fortinet; FortiOS"],
        },
    ]
    combined = extract_llm_summary(features_desc)
    assert combined is not None
    assert "CVE-2026-4444 trên Fortinet FortiOS" in combined
    assert "Cập nhật: CISA vừa bổ sung lỗ hổng này vào danh mục KEV" in combined
