from __future__ import annotations

import json
from pathlib import Path

import pytest

from mbi.application.stages import validate_extraction, validate_synthesis
from mbi.errors import ValidationError


@pytest.fixture
def schema_dir() -> Path:
    return Path(__file__).parents[1] / "mbi" / "schemas"


@pytest.fixture
def profile_data_schema_dir(tmp_path: Path, schema_dir: Path) -> Path:
    extraction = json.loads((schema_dir / "extraction.schema.json").read_text(encoding="utf-8"))
    observation = extraction["properties"]["accounts"]["items"]["properties"]["observation"]
    observation["properties"]["profile_data"] = {
        "type": "object",
        "additionalProperties": True,
    }
    (tmp_path / "extraction.schema.json").write_text(
        json.dumps(extraction), encoding="utf-8"
    )
    return tmp_path


def _default_observation(*, message_id: int = 1) -> dict[str, object]:
    return {
        "identifiers": ["CVE-2026-0001"],
        "actors": [],
        "malware": [],
        "victims": [],
        "vendors_products": [],
        "event_time": None,
        "facts": [
            {
                "type": "affected_product",
                "value": "Example product",
                "claim_status": "unverified",
                "evidence": [f"message:{message_id}"],
            }
        ],
        "impact": [],
        "exploitation": [],
        "source_role": "news",
        "confidence": 0.8,
        "summary": "Lỗ hổng CVE-2026-0001 ảnh hưởng đến Example product.",
    }


def extraction_payload(*, message_id: int = 1, rule_id: str = "vulnerability-high"):
    return {
        "accounts": [
            {
                "message_id": message_id,
                "disposition": "matched",
                "matched_rule_ids": [rule_id],
                "evidence": ["CVE-2026-0001 is explicitly named."],
                "observation": _default_observation(message_id=message_id),
            }
        ]
    }


def source_ref(message_id: int, link: str | None = None):
    return {"message_id": message_id, "link": link or f"https://t.me/example/{message_id}"}


def synthesis_payload(*, processed_ids: list[int], matched_rule_ids: list[str] | None = None):
    return {
        "contract_version": "v1",
        "processed_message_ids": processed_ids,
        "excluded_message_ids": [],
        "duplicate_groups": [],
        "overview": "One verified vulnerability report.",
        "findings": [
            {
                "rule_id": rule_id,
                "matched_rule_ids": [rule_id],
                "priority": "high",
                "confidence": 0.8,
                "summary": "A reported vulnerability requires review.",
                "evidence": ["https://t.me/example/1"],
                "uncertainty": [],
                "recommended_actions": [],
                "cves": [],
                "cvss": [],
                "exploitation_status": None,
                "affected_products": [],
                "platforms": [],
                "regions": [],
                "targets": [],
                "malware_or_actor": [],
                "source_refs": [source_ref(1)],
            }
            for rule_id in (matched_rule_ids or [])
        ],
    }


def test_extraction_accepts_complete_known_accounting(schema_dir: Path):
    result = validate_extraction(extraction_payload(), {1}, {"vulnerability-high"}, schema_dir)

    assert result.message_ids == (1,)


def test_extraction_discards_invalid_optional_rule_identity(schema_dir: Path) -> None:
    payload = extraction_payload()
    payload["accounts"][0]["identity_by_rule"] = {  # type: ignore[index]
        "vulnerability-high": {"identifiers": ""},
        "message_id": {"value": "1"},
    }

    result = validate_extraction(payload, {1}, {"vulnerability-high"}, schema_dir)

    assert result.observations[0].identity_by_rule == {}


def test_extraction_rejects_rule_when_profile_data_fails_admission(
    profile_data_schema_dir: Path,
) -> None:
    payload = extraction_payload(rule_id="service-outage-critical")
    payload["accounts"][0]["observation"]["profile_data"] = {"scope": "individual"}  # type: ignore[index]

    with pytest.raises(ValidationError, match=r"service-outage-critical.*scope"):
        validate_extraction(
            payload,
            {1},
            {"service-outage-critical"},
            profile_data_schema_dir,
            rule_admissions={"service-outage-critical": {"scope": ("widespread",)}},
        )


def test_extraction_rejects_non_scalar_profile_data_for_rule_admission(
    profile_data_schema_dir: Path,
) -> None:
    payload = extraction_payload(rule_id="service-outage-critical")
    payload["accounts"][0]["observation"]["profile_data"] = {"scope": ["widespread"]}  # type: ignore[index]

    with pytest.raises(ValidationError, match=r"service-outage-critical.*scope"):
        validate_extraction(
            payload,
            {1},
            {"service-outage-critical"},
            profile_data_schema_dir,
            rule_admissions={"service-outage-critical": {"scope": ("widespread",)}},
        )


def test_sni_individual_app_crash_cannot_match_critical() -> None:
    payload = extraction_payload(rule_id="service-outage-critical")
    payload["accounts"][0]["observation"]["profile_data"] = {  # type: ignore[index]
        "service": "MB Bank App",
        "symptom": "ứng dụng bị văng",
        "scope": "individual",
        "reporter": "Google Play",
        "evidence_message_ids": [1],
    }

    with pytest.raises(ValidationError, match=r"service-outage-critical.*scope"):
        validate_extraction(
            payload,
            {1},
            {"service-outage-critical"},
            Path("config/profiles/sni/schemas"),
            rule_admissions={"service-outage-critical": {"scope": ("widespread",)}},
        )


def test_sni_accepts_individual_app_crash_as_medium() -> None:
    payload = extraction_payload(rule_id="individual-app-stability-issue")
    payload["accounts"][0]["observation"]["profile_data"] = {  # type: ignore[index]
        "service": "MB Bank App",
        "symptom": "ứng dụng bị văng",
        "scope": "individual",
        "reporter": "Google Play",
        "evidence_message_ids": [1],
    }

    result = validate_extraction(
        payload,
        {1},
        {"individual-app-stability-issue"},
        Path("config/profiles/sni/schemas"),
        rule_admissions={
            "individual-app-stability-issue": {"scope": ("individual", "unknown")}
        },
    )

    assert result.observations[0].matched_rule_ids == ("individual-app-stability-issue",)


def test_extraction_preserves_opaque_profile_data(profile_data_schema_dir: Path) -> None:
    payload = extraction_payload()
    payload["accounts"][0]["observation"]["profile_data"] = {
        "service": "MB Bank App",
        "details": {"known": True},
    }  # type: ignore[index]

    result = validate_extraction(
        payload, {1}, {"vulnerability-high"}, profile_data_schema_dir
    )

    assert result.observations[0].profile_data == {
        "service": "MB Bank App",
        "details": {"known": True},
    }


def test_extraction_rejects_duplicate_message_account(schema_dir: Path):
    payload = extraction_payload()
    payload["accounts"].append(payload["accounts"][0].copy())

    with pytest.raises(ValidationError, match="duplicated message ids: 1"):
        validate_extraction(payload, {1}, {"vulnerability-high"}, schema_dir)


def test_extraction_rejects_duplicate_rule_ids_without_schema_unique_items(schema_dir: Path):
    payload = extraction_payload()
    payload["accounts"][0]["matched_rule_ids"] = ["vulnerability-high", "vulnerability-high"]

    with pytest.raises(ValidationError, match="duplicated rule ids: vulnerability-high"):
        validate_extraction(payload, {1}, {"vulnerability-high"}, schema_dir)


def test_codex_output_schemas_avoid_unsupported_unique_items(schema_dir: Path):
    for schema_name in ("extraction.schema.json", "synthesis.schema.json"):
        assert "uniqueItems" not in (schema_dir / schema_name).read_text(encoding="utf-8")
    synthesis = json.loads((schema_dir / "synthesis.schema.json").read_text(encoding="utf-8"))
    extraction = json.loads((schema_dir / "extraction.schema.json").read_text(encoding="utf-8"))
    assert synthesis["properties"]["contract_version"]["type"] == "string"
    assert (
        extraction["properties"]["accounts"]["items"]["properties"]["disposition"]["type"]
        == "string"
    )


@pytest.mark.parametrize(
    ("disposition", "rule_ids", "message"),
    [
        ("matched", [], "matched disposition requires at least one rule id"),
        ("excluded", ["vulnerability-high"], "excluded disposition cannot have rule ids"),
        ("duplicate", ["vulnerability-high"], "duplicate disposition cannot have rule ids"),
    ],
)
def test_extraction_rejects_disposition_rule_contradictions(
    schema_dir, disposition, rule_ids, message
):
    payload = extraction_payload()
    payload["accounts"][0]["disposition"] = disposition
    payload["accounts"][0]["matched_rule_ids"] = rule_ids

    with pytest.raises(ValidationError, match=message):
        validate_extraction(payload, {1}, {"vulnerability-high"}, schema_dir)


def test_extraction_rejects_closed_schema_extra_field(schema_dir: Path):
    payload = extraction_payload()
    payload["unexpected"] = True

    with pytest.raises(ValidationError, match="Additional properties are not allowed"):
        validate_extraction(payload, {1}, {"vulnerability-high"}, schema_dir)


def test_synthesis_rejects_missing_message_id(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1, 2])

    with pytest.raises(ValidationError, match="missing message ids: 3"):
        validate_synthesis(payload, {1, 2, 3}, {"vulnerability-high"}, schema_dir)


def test_synthesis_rejects_unknown_rule(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1], matched_rule_ids=["invented-rule"])

    with pytest.raises(ValidationError, match="unknown rule id"):
        validate_synthesis(payload, {1}, {"vulnerability-high"}, schema_dir)


@pytest.mark.parametrize(
    "field,value", [("contract_version", "v2"), ("confidence", None), ("matched_rule_ids", None)]
)
def test_synthesis_rejects_contract_version_or_required_structured_fields(
    schema_dir: Path, field: str, value: object
):
    payload = synthesis_payload(processed_ids=[1], matched_rule_ids=["vulnerability-high"])
    if value is None:
        payload["findings"][0].pop(field)
    elif field == "contract_version":
        payload[field] = value
    with pytest.raises(ValidationError):
        validate_synthesis(payload, {1}, {"vulnerability-high"}, schema_dir)


def test_synthesis_rejects_smuggled_unknown_plural_rule_id(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1], matched_rule_ids=["vulnerability-high"])
    payload["findings"][0]["matched_rule_ids"] = ["vulnerability-high", "invented-rule"]
    with pytest.raises(ValidationError, match="unknown rule id: invented-rule"):
        validate_synthesis(payload, {1}, {"vulnerability-high"}, schema_dir)


def test_synthesis_rejects_ids_accounted_twice(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1])
    payload["excluded_message_ids"] = [1]

    with pytest.raises(ValidationError, match="duplicated message ids: 1"):
        validate_synthesis(payload, {1}, {"vulnerability-high"}, schema_dir)


def test_synthesis_rejects_extra_message_id(schema_dir: Path):
    with pytest.raises(ValidationError, match="unknown message ids: 2"):
        validate_synthesis(
            synthesis_payload(processed_ids=[1, 2]), {1}, {"vulnerability-high"}, schema_dir
        )


def test_synthesis_derives_counts_instead_of_requiring_llm_counts(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1])

    result = validate_synthesis(payload, {1}, {"vulnerability-high"}, schema_dir)

    assert result.processed_message_ids == (1,)
    assert result.excluded_message_ids == ()


@pytest.mark.parametrize(
    ("profile", "components", "expected_summary"),
    [
        (
            "mti",
            {
                "subject": "CVE-2026-1",
                "technical_change": "cho phép thực thi mã từ xa",
                "impact": "Ảnh hưởng Example Product",
                "status": "chưa xác nhận",
            },
            "CVE-2026-1: cho phép thực thi mã từ xa.",
        ),
        (
            "sni",
            {
                "service": "Ứng dụng MBBank",
                "symptom": "không đăng nhập được",
                "scope": "chưa xác nhận",
                "status": "đang được ghi nhận",
            },
            "Ứng dụng MBBank: không đăng nhập được.",
        ),
    ],
)
def test_synthesis_accepts_each_profile_summary_contract(
    profile: str, components: dict[str, str], expected_summary: str
) -> None:
    payload = synthesis_payload(processed_ids=[1], matched_rule_ids=["vulnerability-high"])
    finding = payload["findings"][0]
    finding.pop("summary")
    finding["summary_components"] = components
    schema_dir = Path("config/profiles") / profile / "schemas"

    result = validate_synthesis(payload, {1}, {"vulnerability-high"}, schema_dir)

    assert result.findings[0].summary.startswith(expected_summary)


@pytest.mark.parametrize(
    ("profile", "components"),
    [
        (
            "mti",
            {"subject": "CVE", "technical_change": "lỗi", "impact": "ảnh hưởng", "status": ""},
        ),
        (
            "sni",
            {"service": "Ứng dụng", "symptom": "lỗi", "scope": "cá nhân", "status": ""},
        ),
    ],
)
def test_profile_synthesis_schema_rejects_blank_summary_component(
    profile: str, components: dict[str, str]
) -> None:
    payload = synthesis_payload(processed_ids=[1], matched_rule_ids=["vulnerability-high"])
    finding = payload["findings"][0]
    finding.pop("summary")
    finding["summary_components"] = components

    with pytest.raises(ValidationError, match="non-empty"):
        validate_synthesis(
            payload,
            {1},
            {"vulnerability-high"},
            Path("config/profiles") / profile / "schemas",
        )


def test_synthesis_duplicate_group_retains_all_source_refs(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1, 2])
    payload["duplicate_groups"] = [
        {
            "canonical_message_id": 1,
            "duplicate_message_ids": [2],
            "source_refs": [source_ref(1), source_ref(2)],
        }
    ]

    result = validate_synthesis(
        payload,
        {1, 2},
        {"vulnerability-high"},
        schema_dir,
        {1: "https://t.me/example/1", 2: "https://t.me/example/2"},
        None,
    )

    assert result.duplicate_groups[0].source_refs[1].message_id == 2


def test_synthesis_accepts_duplicate_group_for_excluded_messages(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1])
    payload["excluded_message_ids"] = [2, 3]
    payload["duplicate_groups"] = [
        {
            "canonical_message_id": 2,
            "duplicate_message_ids": [3],
            "source_refs": [source_ref(2), source_ref(3)],
        }
    ]

    result = validate_synthesis(
        payload,
        {1, 2, 3},
        {"vulnerability-high"},
        schema_dir,
        {
            1: "https://t.me/example/1",
            2: "https://t.me/example/2",
            3: "https://t.me/example/3",
        },
        None,
    )

    assert result.duplicate_groups[0].canonical_message_id == 2


def test_synthesis_rejects_overlapping_duplicate_groups(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1, 2, 3])
    payload["duplicate_groups"] = [
        {
            "canonical_message_id": 1,
            "duplicate_message_ids": [2],
            "source_refs": [source_ref(1), source_ref(2)],
        },
        {
            "canonical_message_id": 3,
            "duplicate_message_ids": [2],
            "source_refs": [source_ref(3), source_ref(2)],
        },
    ]

    with pytest.raises(ValidationError, match="overlapping duplicate message ids: 2"):
        validate_synthesis(payload, {1, 2, 3}, {"vulnerability-high"}, schema_dir)


def test_synthesis_rejects_incorrect_source_link(schema_dir: Path):
    payload = synthesis_payload(processed_ids=[1], matched_rule_ids=["vulnerability-high"])
    payload["findings"][0]["source_refs"][0]["link"] = "https://wrong.example/1"
    with pytest.raises(ValidationError, match="source link does not match message 1"):
        validate_synthesis(
            payload, {1}, {"vulnerability-high"}, schema_dir, {1: "https://t.me/example/1"}, None
        )


@pytest.mark.parametrize(
    "evidence",
    [
        "No message content was available for classification.",
        "Input content unavailable for classification.",
        "The supplied input and rules files could not be read, so no supported matching evidence is available.",
    ],
)
def test_extraction_rejects_unsupported_evidence_as_analysis_failure(
    schema_dir: Path, evidence: str
):
    payload = extraction_payload()
    payload["accounts"][0]["disposition"] = "excluded"
    payload["accounts"][0]["matched_rule_ids"] = []
    payload["accounts"][0]["evidence"] = [evidence]

    with pytest.raises(ValidationError, match="unsupported analyzer evidence"):
        validate_extraction(payload, {1}, {"vulnerability-high"}, schema_dir)


def _observation_payload() -> dict[str, object]:
    return {
        "identifiers": [],
        "actors": ["xyz"],
        "malware": [],
        "victims": ["acme"],
        "vendors_products": [],
        "event_time": "2026-08-25T00:00:00Z",
        "facts": [
            {
                "type": "exfiltration",
                "value": "200 GB",
                "claim_status": "confirmed",
                "evidence": ["message:42"],
            }
        ],
        "impact": ["exfiltration"],
        "exploitation": [],
        "source_role": "news",
        "confidence": 0.92,
        "summary": "Nhóm tấn công đánh cắp 200 GB dữ liệu từ acme.",
    }


def test_extraction_requires_evidenced_observation_features(schema_dir: Path) -> None:
    payload = extraction_payload(message_id=42)
    payload["accounts"][0]["observation"] = _observation_payload()
    result = validate_extraction(payload, {42}, {"vulnerability-high"}, schema_dir)
    assert result.observations[0].message_id == 42


def test_extraction_rejects_fact_without_message_evidence(schema_dir: Path) -> None:
    payload = extraction_payload(message_id=42)
    observation = _observation_payload()
    fact = dict(observation["facts"][0])  # type: ignore[index]
    fact["evidence"] = []
    observation["facts"] = [fact]
    payload["accounts"][0]["observation"] = observation
    with pytest.raises(ValidationError, match="evidence"):
        validate_extraction(payload, {42}, {"vulnerability-high"}, schema_dir)


def test_extraction_handles_freeform_event_time_gracefully(schema_dir: Path) -> None:
    payload = extraction_payload(message_id=42)
    observation = _observation_payload()
    observation["event_time"] = "cuối năm 2024"
    payload["accounts"][0]["observation"] = observation
    result = validate_extraction(payload, {42}, {"vulnerability-high"}, schema_dir)
    assert result.observations[0].event_time is None


def test_extraction_derives_highest_matched_rule_priority(schema_dir: Path) -> None:
    payload = extraction_payload(rule_id="rule-low")
    payload["accounts"][0]["matched_rule_ids"] = ["rule-low", "rule-critical"]

    result = validate_extraction(
        payload,
        {1},
        {"rule-low", "rule-critical"},
        schema_dir,
        {"rule-low": "low", "rule-critical": "critical"},
        {"critical": 100, "high": 80, "medium": 50, "low": 20},
    )

    assert result.observations[0].priority == "critical"


def test_synthesis_normalizes_uppercase_priority(schema_dir: Path) -> None:
    payload = synthesis_payload(processed_ids=[1], matched_rule_ids=["vulnerability-high"])
    payload["findings"][0]["priority"] = "HIGH"
    result = validate_synthesis(
        payload,
        {1},
        {"vulnerability-high"},
        schema_dir,
        allowed_priorities={"critical", "high", "medium", "low"},
    )
    assert result.findings[0].priority == "high"


def test_synthesis_derives_highest_matched_rule_priority(schema_dir: Path) -> None:
    payload = synthesis_payload(processed_ids=[1], matched_rule_ids=["rule-low"])
    payload["findings"][0]["matched_rule_ids"] = ["rule-low", "rule-critical"]
    payload["findings"][0]["priority"] = "low"

    result = validate_synthesis(
        payload,
        {1},
        {"rule-low", "rule-critical"},
        schema_dir,
        allowed_priorities={"critical", "high", "medium", "low"},
        rule_priorities={"rule-low": "low", "rule-critical": "critical"},
        priority_ranks={"critical": 100, "high": 80, "medium": 50, "low": 20},
    )

    assert result.findings[0].priority == "critical"


def test_validate_extraction_preserves_optional_observation_summary(schema_dir: Path) -> None:
    payload = extraction_payload(message_id=42, rule_id="vulnerability-high")
    payload["accounts"][0]["observation"]["summary"] = (
        "  Vite Dev Server tồn tại lỗ hổng RCE GHSA-P4F5-76Q4-FFQ7.  "
    )

    result = validate_extraction(payload, {42}, {"vulnerability-high"}, schema_dir)

    assert result.observations[0].summary == "Vite Dev Server tồn tại lỗ hổng RCE GHSA-P4F5-76Q4-FFQ7."
