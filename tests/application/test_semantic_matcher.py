"""Unit tests for semantic vector matcher and index."""

from __future__ import annotations

from pathlib import Path

from mbi.adapters.analysis.semantic_matcher import (
    TFIDFVectorEncoder,
    cosine_similarity,
)
from mbi.adapters.state.semantic_store import SemanticIncidentIndex


def test_vector_encoder_produces_normalized_vector() -> None:
    encoder = TFIDFVectorEncoder(dimensions=256)
    vec = encoder.encode("Apache Log4j RCE vulnerability CVE-2021-44228")
    assert len(vec) == 256
    # Check L2 norm is ~1.0
    norm = sum(x * x for x in vec)
    assert abs(norm - 1.0) < 1e-4


def test_cosine_similarity_identical_and_different_texts() -> None:
    encoder = TFIDFVectorEncoder(dimensions=256)
    v1 = encoder.encode("Banking trojan malware targeting Android users in Vietnam")
    v2 = encoder.encode("Android banking malware Trojan campaign in VN")
    v3 = encoder.encode("Cisco IOS router firmware upgrade release notes")

    sim_related = cosine_similarity(v1, v2)
    sim_unrelated = cosine_similarity(v1, v3)

    assert sim_related > sim_unrelated
    assert sim_related > 0.45
    assert sim_unrelated < 0.25


def test_semantic_incident_index_persists_and_searches(tmp_path: Path) -> None:
    db_path = tmp_path / "test_vec.sqlite"
    index = SemanticIncidentIndex(db_path)

    index.index_incident(
        "inc-lockbit",
        "LockBit 3.0 ransomware campaign targeting financial institutions with double extortion",
    )
    index.index_incident(
        "inc-ddos",
        "Distributed Denial of Service attack against Vietnamese banking portals and payment gateway",
    )

    # Search for ransomware
    matches = index.search("LockBit ransomware extortion attack on bank", min_score=0.40)
    assert len(matches) > 0
    assert matches[0].incident_id == "inc-lockbit"

    # Search for ddos
    ddos_matches = index.search("DDoS attack on banking portal gateway", min_score=0.40)
    assert len(ddos_matches) > 0
    assert ddos_matches[0].incident_id == "inc-ddos"

    # Test delete
    index.delete_incident("inc-lockbit")
    assert len(index.search("LockBit ransomware extortion", min_score=0.40)) == 0
