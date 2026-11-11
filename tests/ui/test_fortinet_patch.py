"""Fortinet PSIRT patch report: scraping source, cohort, và report data contract."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from ui._lib.report_generator.fortinet_patch import (
    FortinetAdvisory,
    FortinetPatchError,
    build_report_data,
    fetch_psirt_advisories,
    parse_psirt_list,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"
LIST_SAMPLE = FIXTURES / "psirt_list_sample.html"
DETAIL_SAMPLE = FIXTURES / "psirt_detail_fg-ir-26-219.html"


def _advisory(cve: str, *, cvss: str | None, severity: str = "High", exploited: str = "No", **kw) -> FortinetAdvisory:
    base = dict(
        fgir=f"FG-IR-26-{cve[-3:]}",
        title=f"Sample issue {cve}",
        cve=cve,
        severity=severity,
        cvss3=cvss,
        known_exploited=exploited,
        attack_type=kw.pop("attack_type", "Authenticated"),
        products=["FortiManager 7.6.0"],
        affected_versions=["FortiManager 7.6: 7.6.0 through 7.6.7 → Upgrade to 7.6.8"],
    )
    base.update(kw)
    return FortinetAdvisory(**base)


def test_parse_psirt_list_rows() -> None:
    advisories = parse_psirt_list(LIST_SAMPLE.read_text(encoding="utf-8"))
    assert len(advisories) == 2
    first = advisories[0]
    assert first.fgir == "FG-IR-26-190"
    assert first.cve == "CVE-2025-61625"
    assert first.severity == "High"
    assert first.attack_type == "Authenticated"
    assert first.published == "Nov 10, 2026"
    assert first.products and first.products[0].startswith("FortiAnalyzer 7.6.4")
    second = advisories[1]
    assert second.cve == "CVE-2026-126253"
    assert second.severity == "Critical"
    assert second.attack_type == "Unauthenticated"


def test_enrich_from_detail_parses_cvss_and_versions() -> None:
    from ui._lib.report_generator.fortinet_patch import enrich_from_detail

    adv = _advisory("CVE-2026-126170", cvss=None, severity="", fgir="FG-IR-26-219")

    class _Resp:
        status_code = 200
        text = DETAIL_SAMPLE.read_text(encoding="utf-8")

    with patch("requests.get", return_value=_Resp()):
        enrich_from_detail(adv)
    assert adv.cvss3 == "9.8"
    assert adv.known_exploited == "No"
    assert adv.severity == "Critical"
    assert adv.summary.startswith("An Improper Encoding")
    assert len(adv.affected_versions) >= 3
    assert any("FortiManager 8.0: 8.0.0 through 8.0.2" in v for v in adv.affected_versions)


def test_build_report_data_deep_dives_only_cvss_9_up() -> None:
    advisories = [
        _advisory("CVE-2026-000001", cvss="8.9", severity="High"),
        _advisory("CVE-2026-000002", cvss="9.8", severity="Critical"),
        _advisory("CVE-2026-000003", cvss="9.0", severity="Critical"),
    ]
    report = build_report_data(advisories, publish_date="2026-11-10", report_code="MTI-1011202602")
    assert report.total_count == 3
    assert report.publish_label == "10/11/2026"
    assert report.severity_counts == [("Critical", 2), ("High", 1)]
    assert [ev.cve_id for ev in report.deep_dive_evidence] == ["CVE-2026-000002", "CVE-2026-000003"]
    # phien_ban đầu vào đã định dạng tiếng Việt: "Product: A – B", không có "through"/"→"
    evidence_lines = report.deep_dive_evidence[0].affected_products
    assert evidence_lines and all(" through " not in v and "→" not in v for v in evidence_lines)
    assert any(" – " in v for v in evidence_lines)
    # bảng tổng hợp: mọi CVE, sắp theo CVSS giảm dần
    assert [row[0] for row in report.table_rows] == ["CVE-2026-000002", "CVE-2026-000003", "CVE-2026-000001"]
    assert report.exploited == []


def test_build_report_data_marks_exploited_and_unauth_notes() -> None:
    advisories = [
        _advisory("CVE-2026-000004", cvss="9.1", severity="Critical", exploited="Yes"),
        _advisory("CVE-2026-000005", cvss="7.0", severity="High", attack_type="Unauthenticated"),
    ]
    report = build_report_data(advisories, publish_date="2026-11-10", report_code="MTI-1011202603")
    assert report.exploited == ["CVE-2026-000004"]
    exploited_row = report.table_rows[0]
    assert exploited_row[5] == "Đang bị khai thác"
    assert report.table_rows[1][5] == "Không cần xác thực"


def test_fetch_psirt_advisories_paginates_until_older_date(tmp_path: Path) -> None:
    page_nov10 = LIST_SAMPLE.read_text(encoding="utf-8")
    older_page = (
        '<div class="row" id="fwb_id_1">'
        "<b>FG-IR-26-001 Old advisory</b><br><b class=\"cve\">CVE-2026-000009</b></div>"
        "<small><b>Published:</b> <br>Nov 1, 2026</small>"
        "<p><b>High</b></p>"
    )
    detail_html = DETAIL_SAMPLE.read_text(encoding="utf-8")

    calls: list[str] = []

    class _Resp:
        status_code = 200

        def __init__(self, text: str):
            self.text = text

    def _fake_get(url: str, **kw) -> _Resp:
        calls.append(url)
        if "page=" in url:
            return _Resp(page_nov10 if "page=1" in url else older_page)
        return _Resp(detail_html)

    target = "ui._lib.report_generator.fortinet_patch.requests.get"
    with patch(target, side_effect=_fake_get):
        advisories = fetch_psirt_advisories("2026-11-10", cache_dir=tmp_path)
    assert len(advisories) == 2
    assert all(a.published == "Nov 10, 2026" for a in advisories)
    # nâng cấp từ trang chi tiết cho cả 2 advisory
    assert all(a.cvss3 for a in advisories)
    # cache đã ghi: lần 2 không gọi HTTP
    calls_before = len(calls)
    with patch(target, side_effect=_fake_get):
        cached = fetch_psirt_advisories("2026-11-10", cache_dir=tmp_path)
    assert len(calls) == calls_before
    assert [a.cve for a in cached] == [a.cve for a in advisories]


def test_fetch_psirt_advisories_empty_day_raises() -> None:
    older_page = (
        '<div class="row" id="fwb_id_1">'
        "<b>FG-IR-26-001 Old advisory</b><br><b class=\"cve\">CVE-2026-000009</b></div>"
        "<small><b>Published:</b> <br>Nov 1, 2026</small>"
        "<p><b>High</b></p>"
    )

    class _Resp:
        status_code = 200
        text = older_page

    with patch("ui._lib.report_generator.fortinet_patch.requests.get", return_value=_Resp()):
        with pytest.raises(FortinetPatchError) as exc:
            fetch_psirt_advisories("2026-11-10")
    assert "2026-11-10" in str(exc.value)
