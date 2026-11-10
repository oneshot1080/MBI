"""Patch Tuesday report data: MSRC Security Update Guide (SUG) OData source.

Nguồn dữ liệu duy nhất cho báo cáo "Thông tin về các bản vá lỗi Patch Tuesday
Microsoft": OData service công khai (không cần key) của portal SUG — cùng nguồn
portal mà các báo cáo gốc trong ``examples/`` được dán tay:

    https://api.msrc.microsoft.com/sug/v2.0/byMonth/vulnerability?$filter=releaseNumber eq 'YYYY-Mon'

Mỗi row vulnerability mang sẵn mọi field report cần: ``tag`` (cột Tag của bảng
cuối), ``cveTitle``, ``severity``, ``impact``, ``exploited``/``publiclyDisclosed``
("Yes"/"No" — nguyên văn câu đỏ disclosed/exploited của báo cáo gốc),
``description`` (HTML) và bài FAQ trong ``articles``.

Cohort của một chu kỳ := các row được Microsoft phân loại độ nghiêm trọng
(``severityId != 0``) trong release đó. Tổng số và breakdown của báo cáo lấy
từ cohort này; bảng cuối tài liệu gom đúng cohort (bảng - tổng nhất quán).
Con số sẽ lệch vài phần trăm so với báo cáo gốc làm cùng tuần phát hành vì
MSRC tiếp tục revise dữ liệu sau release.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import requests

SUG_ODATA_BASE = "https://api.msrc.microsoft.com/sug/v2.0/byMonth"
_PAGE_SIZE = 1000
_REQUEST_TIMEOUT_SECONDS = 120.0

_IMPACT_ORDER = (
    "Leo thang đặc quyền",
    "Remote Code Execution",
    "Information Disclosure",
    "Security Feature Bypass",
    "Denial of Service",
    "Spoofing",
)
_IMPACT_TO_VIETNAMESE = {
    "Elevation of Privilege": "Leo thang đặc quyền",
    "Remote Code Execution": "Remote Code Execution",
    "Information Disclosure": "Information Disclosure",
    "Security Feature Bypass": "Security Feature Bypass",
    "Denial of Service": "Denial of Service",
    "Spoofing": "Spoofing",
}
_OTHER_IMPACT_LABEL = "các loại khác"


class PatchTuesdayError(ValueError):
    """Sáng lỗi dữ liệu Patch Tuesday: tháng chưa publish, CVE chọn không có, ..."""


@dataclass
class CveEvidence:
    cve_id: str
    title_en: str
    description_html: str
    faq_html: list[str]
    cvss3: str | None
    severity: str
    impact: str
    affected_products: list[str]
    msrc_url: str


@dataclass
class PatchTuesdayReportData:
    month_id: str
    month_label: str
    report_code: str
    title: str
    total_count: int
    breakdown: list[tuple[str, int]]
    disclosed: list[str]
    exploited: list[str]
    deep_dive_evidence: list[CveEvidence] = field(default_factory=list)
    table_rows: list[tuple[str, str, str, str]] = field(default_factory=list)


_MONTH_NAMES = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}


def _month_label(month_id: str) -> str:
    year, month = month_id.split("-")
    number = _MONTH_NAMES.get(month)
    if number is None:
        raise PatchTuesdayError(
            f"Month ID không hợp lệ: {month_id} (dạng đúng: YYYY-Mon, ví dụ 2026-Apr)"
        )
    return f"{number:02d}/{year}"


def _report_title(report_code: str, month_label: str) -> str:
    return f"[{report_code}] Thông tin về các bản vá lỗi Patch Tuesday Microsoft tháng {month_label}"


def _cache_path(cache_dir: Path, month_id: str) -> Path:
    return cache_dir / f"{month_id}.json"


def fetch_sug_vulnerabilities(month_id: str, *, cache_dir: Path | None = None) -> list[dict]:
    """Lấy toàn bộ row vulnerability của một release, có cache đĩa.

    Báo lỗi rõ ràng khi MSRC chưa publish tháng đó thay vì stacktrace HTTP.
    """
    if cache_dir is not None:
        cache = _cache_path(cache_dir, month_id)
        if cache.is_file():
            return json.loads(cache.read_text(encoding="utf-8"))

    rows: list[dict] = []
    url: str | None = (
        f"{SUG_ODATA_BASE}/vulnerability"
        f"?$filter=releaseNumber%20eq%20'{month_id}'&$top={_PAGE_SIZE}"
    )
    while url:
        response = requests.get(
            url,
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
        if response.status_code == 404:
            raise PatchTuesdayError(f"MSRC không có release {month_id} trên SUG (HTTP 404)")
        if response.status_code != 200:
            raise PatchTuesdayError(
                f"Không lấy được dữ liệu SUG cho {month_id}: HTTP {response.status_code}"
            )
        payload = response.json()
        rows.extend(payload.get("value") or [])
        url = payload.get("@odata.nextLink")

    if not rows:
        raise PatchTuesdayError(f"MSRC chưa publish dữ liệu cho tháng {month_id}")

    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        _cache_path(cache_dir, month_id).write_text(
            json.dumps(rows, ensure_ascii=False), encoding="utf-8"
        )
    return rows


def fetch_affected_products(month_id: str, cve_ids: list[str]) -> dict[str, list[str]]:
    """Lấy tên sản phẩm bị ảnh hưởng của từng CVE deep-dive trong release.

    Row vulnerability của byMonth không chứa sản phẩm; phải запрос riêng
    ``byMonth/affectedProduct`` cho mỗi CVE. Trả về {cve: [tên sản phẩm unique]}.
    """
    out: dict[str, list[str]] = {}
    for cve in cve_ids:
        rows: list[dict] = []
        url: str | None = (
            f"{SUG_ODATA_BASE}/affectedProduct"
            f"?$filter=releaseNumber%20eq%20'{month_id}'%20and%20cveNumber%20eq%20'{cve}'"
            f"&$top={_PAGE_SIZE}"
        )
        while url:
            response = requests.get(
                url,
                headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
            if response.status_code != 200:
                raise PatchTuesdayError(
                    f"Không lấy được sản phẩm bị ảnh hưởng của {cve} trên SUG:"
                    f" HTTP {response.status_code}"
                )
            payload = response.json()
            rows.extend(payload.get("value") or [])
            url = payload.get("@odata.nextLink")
        out[cve] = sorted(
            {
                str(row.get("baseProductName") or row.get("product") or "")
                for row in rows
                if (row.get("baseProductName") or row.get("product"))
            }
        )
    return out


def _is_cycle_row(row: Mapping) -> bool:
    return bool(row.get("severityId"))


def _status_is_yes(row: Mapping, key: str) -> bool:
    return str(row.get(key) or "").strip().lower() == "yes"


def build_report_data(
    vulns: list[dict],
    *,
    month_id: str,
    report_code: str,
    deep_dive_ids: list[str],
    affected_products: Mapping[str, list[str]] | None = None,
) -> PatchTuesdayReportData:
    """Dựng dữ liệu báo cáo từ danh sách row vulnerability SUG của một release.

    ``deep_dive_ids`` liệt kê CVE cần phân tích sâu; CVE nào không có trong
    release sẽ raise và liệt kê tất cả ID thiếu trong một lần.
    """
    month_label = _month_label(month_id)
    cohort = [row for row in vulns if _is_cycle_row(row)]

    breakdown_counts: dict[str, int] = {label: 0 for label in _IMPACT_ORDER}
    breakdown_counts[_OTHER_IMPACT_LABEL] = 0
    for row in cohort:
        label = _IMPACT_TO_VIETNAMESE.get(str(row.get("impact") or ""), _OTHER_IMPACT_LABEL)
        breakdown_counts[label] += 1
    breakdown = [(label, breakdown_counts[label]) for label in (*_IMPACT_ORDER, _OTHER_IMPACT_LABEL)]

    rows_by_cve: dict[str, dict] = {}
    for row in cohort:
        rows_by_cve.setdefault(row["cveNumber"], row)

    disclosed = sorted(cve for cve, row in rows_by_cve.items() if _status_is_yes(row, "publiclyDisclosed"))
    exploited = sorted(cve for cve, row in rows_by_cve.items() if _status_is_yes(row, "exploited"))

    missing = [cve for cve in deep_dive_ids if cve not in rows_by_cve]
    if missing:
        raise PatchTuesdayError(
            f"CVE không có trong release {month_id}: {', '.join(missing)}"
        )

    affected = affected_products or {}
    deep_dive_evidence = [
        _build_evidence(row, affected.get(cve, [])) for cve, row in rows_by_cve.items() if cve in deep_dive_ids
    ]
    deep_dive_evidence.sort(key=lambda ev: deep_dive_ids.index(ev.cve_id))

    table_rows = [
        (str(row.get("tag") or ""), row["cveNumber"], str(row.get("cveTitle") or ""), str(row.get("severity") or ""))
        for row in cohort
    ]

    return PatchTuesdayReportData(
        month_id=month_id,
        month_label=month_label,
        report_code=report_code,
        title=_report_title(report_code, month_label),
        total_count=len(cohort),
        breakdown=breakdown,
        disclosed=disclosed,
        exploited=exploited,
        deep_dive_evidence=deep_dive_evidence,
        table_rows=table_rows,
    )


def _build_evidence(row: Mapping, affected: list[str]) -> CveEvidence:
    cve_id = str(row.get("cveNumber") or "")
    faq = [
        str(article.get("description") or "")
        for article in (row.get("articles") or [])
        if isinstance(article, Mapping) and article.get("articleType") == "FAQ"
    ]
    return CveEvidence(
        cve_id=cve_id,
        title_en=str(row.get("cveTitle") or ""),
        description_html=str(row.get("description") or ""),
        faq_html=faq,
        cvss3=(str(row["baseScore"]) if row.get("baseScore") not in (None, "") else None),
        severity=str(row.get("severity") or ""),
        impact=str(row.get("impact") or ""),
        affected_products=list(affected),
        msrc_url=f"https://msrc.microsoft.com/update-guide/vulnerability/{cve_id}",
    )
