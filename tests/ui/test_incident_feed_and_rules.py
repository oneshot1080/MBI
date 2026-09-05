"""Unit tests for incident feed and rules manager libraries."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from ui._lib.incident_feed import format_source_url, load_incident_cards
from ui._lib.rules_manager import (
    RuleValidationError,
    add_catalog_item,
    add_rule,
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
        (999, "inc-2026-001", "{}", "new_incident", "{}"),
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
    assert card.event_type == "vulnerability-rce"
    assert card.severity == "CRITICAL"
    assert card.threat_actor == "APT29"
    assert "CVE-2026-1234" in card.cves
    assert "Exchange Server" in card.affected_products
    assert "Financial Institutions" in card.targets
    assert card.source_message_id == 999
    assert card.source_url == "https://t.me/cyber_sec_channel/999"
    assert "CVE-2026-1234" in card.summary and "Exchange Server" in card.summary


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
        ("inc-crit", "vulnerability_rce", "2026-09-01T10:00:00Z", "2026-09-01T10:00:00Z", "[]", "[]"),
    )
    cur.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?)",
        ("inc-high", "malware_campaign", "2026-09-02T10:00:00Z", "2026-09-02T10:00:00Z", "[]", "[]"),
    )
    conn.commit()
    conn.close()

    cards = load_incident_cards(db_path)
    assert [c.severity for c in cards] == ["CRITICAL", "HIGH", "MEDIUM"]
    assert [c.incident_id for c in cards] == ["inc-crit", "inc-high", "inc-med"]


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
            json.dumps([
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
            ]),
        ),
    )

    cur.execute(
        "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
        (
            5001,
            "inc-cve-1",
            json.dumps({
                "identifiers": ["CVE-2024-38077"],
                "vendors_products": ["Windows Remote Desktop Gateway"],
                "actors": ["Storm-0501"],
                "victims": ["Enterprise Networks"],
            }),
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

    # Add to brand new catalog
    doc5 = add_catalog_item(doc4, "banking_services", "Internet Banking")
    assert get_catalogs(doc5)["banking_services"] == ["Internet Banking"]

    # Validation errors
    with pytest.raises(RuleValidationError):
        add_catalog_item(doc5, "banking_services", "  ")

    with pytest.raises(RuleValidationError):
        update_catalog(doc5, "", ["Item"])
