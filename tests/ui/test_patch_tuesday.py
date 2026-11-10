"""Patch Tuesday report: SUG data source, cycle cohort, and report data contract."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from ui._lib.report_generator.patch_tuesday import (
    CveEvidence,
    PatchTuesdayError,
    PatchTuesdayReportData,
    build_report_data,
    fetch_affected_products,
    fetch_sug_vulnerabilities,
)

FIXTURE = Path(__file__).parent.parent / "fixtures" / "sug_vuln_2026_oct_sample.json"


def _fixture_rows() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_cycle_cohort_only_counts_severity_classified_rows() -> None:
    data = build_report_data(
        _fixture_rows(),
        month_id="2026-Oct",
        report_code="MTI-1410202601",
        deep_dive_ids=["CVE-2026-96951"],
    )

    # 12 rows trong fixture, 10 có severityId != 0 -> cohort; 2 rows tái phát
    # chưa phân loại (CVE-2026-118359/CVE-2026-118358) bị loại.
    assert data.total_count == 10
    assert "CVE-2026-118359" not in {row[1] for row in data.table_rows}
    assert "CVE-2026-118358" not in {row[1] for row in data.table_rows}


def test_summary_counts_and_breakdown_order() -> None:
    data = build_report_data(
        _fixture_rows(),
        month_id="2026-Oct",
        report_code="MTI-1410202601",
        deep_dive_ids=["CVE-2026-96951"],
    )

    assert data.month_label == "10/2026"
    assert data.title == "[MTI-1410202601] Thông tin về các bản vá lỗi Patch Tuesday Microsoft tháng 10/2026"
    # thứ tự mục theo báo cáo gốc; tổng đúng bằng cohort
    assert data.breakdown == [
        ("Leo thang đặc quyền", 1),
        ("Remote Code Execution", 1),
        ("Information Disclosure", 1),
        ("Security Feature Bypass", 4),
        ("Denial of Service", 2),
        ("Spoofing", 1),
        ("các loại khác", 0),
    ]
    assert sum(count for _, count in data.breakdown) == data.total_count


def test_disclosed_and_exploited_lists_match_october_zero_days() -> None:
    data = build_report_data(
        _fixture_rows(),
        month_id="2026-Oct",
        report_code="MTI-1410202601",
        deep_dive_ids=["CVE-2026-96951"],
    )

    assert data.disclosed == ["CVE-2026-108398", "CVE-2026-92707"]
    assert data.exploited == ["CVE-2026-96951"]


def test_missing_threat_status_defaults_to_no() -> None:
    data = build_report_data(
        _fixture_rows(),
        month_id="2026-Oct",
        report_code="MTI-1410202601",
        deep_dive_ids=["CVE-2026-96951"],
    )

    # CVE-2026-96196 (bản stripping field) không có exploited/publiclyDisclosed
    # -> mặc định No, không vào disclosed/exploited và không crash.
    assert "CVE-2026-96196" not in data.disclosed
    assert "CVE-2026-96196" not in data.exploited


def test_table_rows_four_columns_from_cohort() -> None:
    data = build_report_data(
        _fixture_rows(),
        month_id="2026-Oct",
        report_code="MTI-1410202601",
        deep_dive_ids=["CVE-2026-96951"],
    )

    assert len(data.table_rows) == 10
    sample = next(row for row in data.table_rows if row[1] == "CVE-2026-96951")
    assert sample[0] == "Windows Shell"
    assert sample[2].startswith("Windows Shell Security Feature Bypass")
    assert sample[3] == "Important"


def test_deep_dive_evidence_built_from_selected_cves() -> None:
    data = build_report_data(
        _fixture_rows(),
        month_id="2026-Oct",
        report_code="MTI-1410202601",
        deep_dive_ids=["CVE-2026-96951", "CVE-2026-92707"],
        affected_products={
            "CVE-2026-96951": ["Windows Server 2022", "Windows 11"],
            "CVE-2026-92707": ["Microsoft .NET Framework 8.0"],
        },
    )

    assert [ev.cve_id for ev in data.deep_dive_evidence] == ["CVE-2026-96951", "CVE-2026-92707"]
    first = data.deep_dive_evidence[0]
    assert isinstance(first, CveEvidence)
    assert first.cvss3 == "8.8"
    assert first.severity == "Important"
    assert first.impact == "Security Feature Bypass"
    assert first.affected_products == ["Windows Server 2022", "Windows 11"]
    assert first.msrc_url == "https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-96951"
    assert "command injection" in first.description_html
    assert first.faq_html and "Mark of the Web" in first.faq_html[0]


def test_unknown_deep_dive_id_raises_listing_all_missing() -> None:
    with pytest.raises(PatchTuesdayError) as exc:
        build_report_data(
            _fixture_rows(),
            month_id="2026-Oct",
            report_code="MTI-1504202601",
            deep_dive_ids=["CVE-2026-96951", "CVE-2026-999999", "CVE-2026-888888"],
        )

    assert "CVE-2026-999999" in str(exc.value)
    assert "CVE-2026-888888" in str(exc.value)
    assert "CVE-2026-96951" not in str(exc.value).replace("CVE-2026-96951", "", 1)  # không liệt kê cái hợp lệ


def test_fetch_404_raises_patch_tuesday_error() -> None:
    class _Resp404:
        status_code = 404
        def raise_for_status(self):
            raise ConnectionError("403/404 style failure")

    with patch("requests.get", return_value=_Resp404()):
        with pytest.raises(PatchTuesdayError) as exc:
            fetch_sug_vulnerabilities("2026-Dec-unknown")
    assert "2026-Dec-unknown" in str(exc.value)


def test_fetch_empty_release_raises_not_published() -> None:
    class _RespEmpty:
        status_code = 200

        def raise_for_status(self):
            return None
        def json(self):
            return {"value": []}

    with patch("requests.get", return_value=_RespEmpty()):
        with pytest.raises(PatchTuesdayError) as exc:
            fetch_sug_vulnerabilities("2026-Dec")
    assert "chưa publish" in str(exc.value)


def test_fetch_pages_via_nextlink_and_caches(tmp_path: Path) -> None:
    calls = []

    class _Page:
        def __init__(self, payload):
            self._payload = payload
        status_code = 200

        def raise_for_status(self):
            return None
        def json(self):
            return self._payload

    payloads = [
        {"value": [{"cveNumber": "CVE-2026-1", "severityId": 100000001}],
         "@odata.nextLink": "https://example.test/page2"},
        {"value": [{"cveNumber": "CVE-2026-2", "severityId": 100000001}]},
    ]

    class _Session:
        @staticmethod
        def _record(url):
            calls.append(url)
            return _Page(payloads[len(calls) - 1])

    with patch("requests.get", side_effect=lambda url, **kw: _Session._record(url)):
        rows = fetch_sug_vulnerabilities("2026-Oct", cache_dir=tmp_path)

    assert [r["cveNumber"] for r in rows] == ["CVE-2026-1", "CVE-2026-2"]
    assert len(calls) == 2

    calls_before_cache = len(calls)
    with patch("requests.get", side_effect=lambda url, **kw: calls.append(url) or pytest.fail("không được gọi HTTP lần 2")):
        cached = fetch_sug_vulnerabilities("2026-Oct", cache_dir=tmp_path)
    assert len(calls) == calls_before_cache
    assert cached == rows

    # return type là contract cho task sau
    assert isinstance(rows, list)


def test_fetch_affected_products_pages_and_dedupes_product_names() -> None:
    class _Page:
        def __init__(self, payload):
            self._payload = payload
        status_code = 200

        def raise_for_status(self):
            return None
        def json(self):
            return self._payload

    payloads = [
        {"value": [{"baseProductName": "Windows Server 2022"},
                   {"product": "Windows 11 Version 24H2"}],
         "@odata.nextLink": "https://example.test/page2"},
        {"value": [{"baseProductName": "Windows Server 2022"},
                   {"baseProductName": "Windows 10 Version 22H2"}]},
    ]

    with patch("requests.get", side_effect=lambda url, **kw: _Page(payloads.pop(0))):
        affected = fetch_affected_products("2026-Oct", ["CVE-2026-96951"])

    assert affected == {"CVE-2026-96951": [
        "Windows 10 Version 22H2", "Windows 11 Version 24H2", "Windows Server 2022",
    ]}


def test_fetch_affected_products_http_error_raises_patch_tuesday_error() -> None:
    class _Resp500:
        status_code = 500

    with patch("requests.get", return_value=_Resp500()):
        with pytest.raises(PatchTuesdayError) as exc:
            fetch_affected_products("2026-Oct", ["CVE-2026-96951"])
    assert "CVE-2026-96951" in str(exc.value)


# ---------------------------------------------------------------- Task 2: LLM adapter


from unittest.mock import AsyncMock  # noqa: E402

from ui._lib.report_generator.ai_adapters import ApiDraftingAdapter  # noqa: E402
from ui._lib.report_generator.patch_tuesday import CveEvidence as E2  # noqa: E402


def _ev(cve: str, impact: str = "Security Feature Bypass", title: str = "Windows Shell Security Feature Bypass Vulnerability") -> E2:
    return E2(
        cve_id=cve,
        title_en=title,
        description_html=f"<p>Command injection in {cve} allows an unauthorized attacker to bypass a security feature.</p>",
        faq_html=["<p>An attacker who successfully exploited the vulnerability could evade Mark of the Web (MOTW) defenses.</p>"],
        cvss3="8.8",
        severity="Important",
        impact=impact,
        affected_products=["Windows Server 2022", "Windows 11"],
        msrc_url=f"https://msrc.microsoft.com/update-guide/vulnerability/{cve}",
    )


def _payload(cve: str, title_vi: str = "Lỗ hổng nâng quyền trên Windows Shell") -> dict:
    return {
        "deep_dives": [
            {
                "cve_id": cve,
                "title_vi": title_vi,
                "cvss": "8.8",
                "khai_thac_thanh_cong": "Khai thác lỗ hổng thành công, tin tặc có thể nâng quyền trên hệ thống nạn nhân.",
                "nguyen_nhan": ["Lỗ hổng nằm trong Windows Shell do xử lý không đúng các phần tử đặc biệt."],
                "dieu_kien": ["Tin tặc cần lừa nạn nhân thao tác với nội dung độc hại."],
                "phien_ban": ["Windows Server 2022", "Windows 11"],
                "khuyen_cao": "Thực hiện bản vá Patch Tuesday tháng 10/2026 hoặc bản vá trực tiếp cho lỗ hổng từ trang chủ Microsoft.",
                "link": f"https://msrc.microsoft.com/update-guide/vulnerability/{cve}",
            }
        ]
    }


async def test_draft_patch_tuesday_builds_prompt_and_maps_deep_dives() -> None:
    adapter = ApiDraftingAdapter()
    evidence = _ev("CVE-2026-96951")
    mock = AsyncMock(return_value=_payload("CVE-2026-96951"))

    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=mock),
    ):
        result = await adapter.draft_patch_tuesday([evidence], profile_id="mti")

    prompt = mock.call_args.args[0]
    assert "CVE-2026-96951" in prompt
    assert "Windows Shell Security Feature Bypass Vulnerability" in prompt
    assert "Mark of the Web" in prompt  # FAQ là nguyên liệu câu khai thác
    assert "Patch Tuesday" in prompt  # prompt file riêng của module

    assert len(result) == 1
    dive = result[0]
    assert dive["cve_id"] == "CVE-2026-96951"
    assert "leo thang đặc quyền" in dive["title_vi"]  # canonicalize "nâng quyền"
    assert "leo thang đặc quyền" in dive["khai_thac_thanh_cong"]
    assert dive["cvss"] == "8.8"
    assert dive["phien_ban"] == ["Windows Server 2022", "Windows 11"]


async def test_draft_patch_tuesday_keeps_evidence_order_for_multiple_cves() -> None:
    adapter = ApiDraftingAdapter()
    evidences = [_ev("CVE-2026-92707", impact="Denial of Service"), _ev("CVE-2026-96951")]
    payload = {"deep_dives": [_payload("CVE-2026-92707")["deep_dives"][0], _payload("CVE-2026-96951")["deep_dives"][0]]}

    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=payload)),
    ):
        result = await adapter.draft_patch_tuesday(evidences, profile_id="mti")

    assert [d["cve_id"] for d in result] == ["CVE-2026-92707", "CVE-2026-96951"]
    assert result[0]["dieu_kien"]


async def test_draft_patch_tuesday_rejects_schema_violation() -> None:
    adapter = ApiDraftingAdapter()
    bad = _payload("CVE-2026-96951")
    del bad["deep_dives"][0]["nguyen_nhan"]

    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=bad)),
    ):
        with pytest.raises(RuntimeError, match="không đúng schema"):
            await adapter.draft_patch_tuesday([_ev("CVE-2026-96951")])


async def test_draft_patch_tuesday_rejects_cve_drift() -> None:
    adapter = ApiDraftingAdapter()

    # model trả về CVE không nằm trong danh sách chọn
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=_payload("CVE-2026-999999"))),
    ):
        with pytest.raises(RuntimeError, match="không khớp"):
            await adapter.draft_patch_tuesday([_ev("CVE-2026-96951")])

    # model bỏ quên một CVE được chọn
    partial = {"deep_dives": [_payload("CVE-2026-92707")["deep_dives"][0]]}
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=partial)),
    ):
        with pytest.raises(RuntimeError, match="không khớp"):
            await adapter.draft_patch_tuesday(
                [_ev("CVE-2026-92707"), _ev("CVE-2026-96951")]
            )


async def test_draft_patch_tuesday_falls_back_when_unavailable() -> None:
    adapter = ApiDraftingAdapter()

    with patch.object(adapter, "is_available", return_value=False):
        result = await adapter.draft_patch_tuesday([_ev("CVE-2026-96951")])

    assert len(result) == 1
    dive = result[0]
    assert dive["cve_id"] == "CVE-2026-96951"
    assert "vượt qua biện pháp bảo mật" in dive["title_vi"]  # mapping impact SFB của fallback
    assert dive["link"] == "https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-96951"
    assert dive["khuyen_cao"].startswith("Thực hiện bản vá Patch Tuesday")
