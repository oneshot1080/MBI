"""Unit tests for semantic vector matcher."""

from __future__ import annotations

from mbi.adapters.analysis.semantic_matcher import (
    TFIDFVectorEncoder,
    cosine_similarity,
)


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
