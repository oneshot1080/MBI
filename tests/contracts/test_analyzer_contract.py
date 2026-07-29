from __future__ import annotations

from typing import get_type_hints

from mti_digest.application.analysis_pipeline import AnalysisBackend


def test_analysis_backend_contract_exposes_raw_provider_operations_only() -> None:
    hints = get_type_hints(AnalysisBackend.extract)

    assert "call" in hints
    assert "artifacts" in hints
    assert "return" in hints
    assert "AnalysisResult" not in str(hints["return"])
