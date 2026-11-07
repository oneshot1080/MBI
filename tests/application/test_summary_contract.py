import json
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


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda schema: schema["x-mbi-summary"].update(
                {"fields": ["subject", "subject"]}
            ),
            "duplicate",
        ),
        (
            lambda schema: schema["properties"]["findings"]["items"]["properties"][
                "summary_components"
            ]["properties"].pop("status"),
            "status",
        ),
        (
            lambda schema: schema["x-mbi-summary"].update(
                {"template": "{subject}: {undeclared}"}
            ),
            "undeclared",
        ),
    ],
)
def test_summary_contract_rejects_invalid_schema_metadata(
    tmp_path: Path, mutate, message: str
) -> None:
    schema = json.loads(
        Path("config/profiles/mti/schemas/synthesis.schema.json").read_text(encoding="utf-8")
    )
    mutate(schema)
    path = tmp_path / "synthesis.schema.json"
    path.write_text(json.dumps(schema), encoding="utf-8")

    with pytest.raises(ValidationError, match=message):
        SummaryContract.from_schema(path)
