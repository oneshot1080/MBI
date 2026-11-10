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
        ("Các loại khác", 0),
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
