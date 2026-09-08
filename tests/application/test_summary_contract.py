from pathlib import Path

import pytest

from mbi.application.summary_contract import SummaryContract
from mbi.errors import ValidationError


def test_summary_contract_composes_mti_summary() -> None:
    contract = SummaryContract(
        ("subject", "technical_change", "impact", "status"),
        "{subject}: {technical_change}. {impact} Tình trạng: {status}.",
    )

    summary = contract.compose(
        {
            "subject": "CVE-2026-1",
            "technical_change": "cho phép thực thi mã từ xa",
            "impact": "Ảnh hưởng sản phẩm X.",
            "status": "đang khai thác",
        }
    )

    assert summary == (
        "CVE-2026-1: cho phép thực thi mã từ xa. Ảnh hưởng sản phẩm X. "
        "Tình trạng: đang khai thác."
    )


def test_summary_contract_rejects_blank_component() -> None:
    contract = SummaryContract(("subject", "impact"), "{subject}. {impact}.")

    with pytest.raises(ValidationError, match="summary_components.impact"):
        contract.compose({"subject": "A", "impact": " "})


@pytest.mark.parametrize("profile", ("mti", "sni"))
def test_summary_contract_loads_profile_schema(profile: str) -> None:
    schema = Path("config/profiles") / profile / "schemas" / "synthesis.schema.json"

    contract = SummaryContract.from_schema(schema)

    assert contract.fields
