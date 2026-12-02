"""Unit tests for the x-mti-news gold-label orchestration validators."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

MBI_ROOT = Path(__file__).resolve().parents[2]
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from tools.local_finetune.x_gold_label import (  # noqa: E402
    canonicalize_cve_text,
    normalize_and_validate,
)

SRC = {
    "synthetic_obs_id": 3022700,
    "clean_text": (
        "Lỗ hổng nghiêm trọng CVE-2026-25769 trong Wazuh cho phép thực thi mã từ xa (RCE)."
    ),
}


def _label(**overrides):
    base = {
        "id": 3022700,
        "d": "M",
        "r": ["vulnerability"],
        "s": "Lỗ hổng CVE-2026-25769 trong Wazuh cho phép thực thi mã từ xa.",
        "g": ["rce"],
        "c": ["CVE-2026-25769"],
        "p": ["Wazuh; Wazuh"],
    }
    base.update(overrides)
    return base


def test_excluded_label_stays_minimal() -> None:
    norm, errors = normalize_and_validate({"id": 3022700, "d": "E", "s": "bỏ qua"}, SRC)

    assert errors == []
    assert norm == {"id": 3022700, "d": "E"}


def test_matched_label_is_normalized() -> None:
    norm, errors = normalize_and_validate(_label(g=["RCE", "not-a-tag"]), SRC)

    assert errors == []
    assert norm is not None
    assert norm["g"] == ["rce"]
    assert norm["c"] == ["CVE-2026-25769"]


def test_hallucinated_cve_is_rejected() -> None:
    norm, errors = normalize_and_validate(_label(c=["CVE-2026-25769", "CVE-2026-99999"]), SRC)

    assert norm is None
    assert any("hallucinated" in e for e in errors)


def test_vulnerability_must_carry_every_source_cve() -> None:
    src = dict(SRC, clean_text=SRC["clean_text"] + " Liên quan CVE-2026-11111.")
    norm, errors = normalize_and_validate(_label(), src)

    assert norm is None
    assert any("missing explicit source CVEs" in e for e in errors)


def test_vendor_bulletin_requires_advisory_or_cycle() -> None:
    norm, errors = normalize_and_validate(_label(r=["vendor-bulletin"]), SRC)

    assert norm is None
    assert any("vendor-bulletin requires" in e for e in errors)

    norm, errors = normalize_and_validate(
        _label(r=["vendor-bulletin"], rc="microsoft:patch-tuesday:2026-12"), SRC
    )

    assert errors == []
    assert norm is not None and norm["rc"] == "microsoft:patch-tuesday:2026-12"


def test_id_mismatch_is_rejected() -> None:
    norm, errors = normalize_and_validate(_label(id=999), SRC)

    assert norm is None
    assert any("id mismatch" in e for e in errors)


def test_unicode_dash_cve_is_canonicalized() -> None:
    src = {
        "synthetic_obs_id": 3144600,
        "clean_text": "Drupal có lỗ hổng CVE\u20112026\u2011132165 đã bị khai thác thực tế.",
    }
    label = {
        "id": 3144600,
        "d": "M",
        "r": ["vulnerability"],
        "s": "Lỗ hổng CVE-2026-132165 trong Drupal Core đã bị khai thác thực tế.",
        "c": ["CVE-2026-132165"],
        "p": ["Drupal; Drupal Core"],
    }

    norm, errors = normalize_and_validate(label, src)

    assert errors == []
    assert norm is not None and norm["c"] == ["CVE-2026-132165"]
    assert canonicalize_cve_text("CVE\u20112026\u2011132165") == "CVE-2026-132165"


@pytest.mark.parametrize("bad", [None, [], "M", {"d": "M"}])
def test_malformed_entries_are_rejected(bad) -> None:
    norm, errors = normalize_and_validate(bad, SRC)

    assert norm is None
    assert errors
