"""MongoDB Release Notes + MITRE CVE 5.2 data source for Quick Alert reports.

Nguồn dữ liệu chính thức (không cần API key):
1. Trang Release Notes MongoDB (mặc định nhánh 9.0):
   ``https://www.mongodb.com/docs/manual/release-notes/9.0/``
   Mỗi bản phát hành nằm dưới thẻ ``<h3>`` dạng ``9.0.7 - Nov 10, 2026`` kèm
   danh sách mã CVE được vá trong bản đó.
2. MITRE CVE 5.2 API (do CNA MongoDB công bố):
   ``https://cveawg.mitre.org/api/cve/{CVE-ID}``
   Cung cấp tiêu đề, mô tả kỹ thuật, điểm CVSS v3.1, và danh sách đầy đủ các
   nhánh phiên bản bị ảnh hưởng (``version`` .. ``lessThan``).

Báo cáo "Cảnh báo nhanh về các lỗ hổng mới trên MongoDB" lọc các lỗ hổng có
mức độ nghiêm trọng theo CVSS v3.1 từ Cao (High, >= 7.0) đến Nghiêm trọng
(Critical, >= 9.0).
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import requests

DEFAULT_RELEASE_NOTES_URL = "https://www.mongodb.com/docs/manual/release-notes/9.0/"
MITRE_CVE_API_BASE = "https://cveawg.mitre.org/api/cve"
CVE_RECORD_URL_BASE = "https://www.cve.org/CVERecord?id="
_REQUEST_TIMEOUT_SECONDS = 60.0

_SEVERITY_TO_VI = {
    "CRITICAL": "Nghiêm trọng",
    "HIGH": "Cao",
    "MEDIUM": "Trung bình",
    "LOW": "Thấp",
}

_MONTH_MAP = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}


class MongoDbPatchError(ValueError):
    """Lỗi dữ liệu báo cáo MongoDB: không tìm thấy bản phát hành, không có CVE, lỗi HTTP..."""


@dataclass
class MongoDbCveRecord:
    cve_id: str
    title_en: str
    description_en: str
    cvss3_score: float
    cvss3_severity: str
    severity_vi: str
    affected_ranges: list[str] = field(default_factory=list)
    fixed_versions: list[tuple[str, str]] = field(default_factory=list)
    reference_url: str = ""
    cwe_id: str = ""


@dataclass
class MongoDbPatchReportData:
    release_version: str
    publish_date: str
    publish_label: str
    report_code: str
    title: str
    total_cve_count: int
    filtered_count: int
    has_critical: bool
    has_high: bool
    summary_impact: str
    cve_records: list[MongoDbCveRecord] = field(default_factory=list)
    table_rows: list[dict[str, Any]] = field(default_factory=list)
    fixed_version_bullets: list[str] = field(default_factory=list)


_H3_RE = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_HEADING_VERSION_DATE_RE = re.compile(
    r"^(?P<version>\d+\.\d+\.\d+)\s*[–-]\s*(?P<month>[A-Za-z]{3,4})\.?\s+(?P<day>\d{1,2}),\s*(?P<year>\d{4})\b"
)
_CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,}\b")


def _strip_tags(html: str) -> str:
    return re.sub(r"\s+", " ", _TAG_RE.sub(" ", html)).strip()


def _parse_heading_date(month_str: str, day_str: str, year_str: str) -> str:
    month_num = _MONTH_MAP.get(month_str.lower().rstrip("."))
    if not month_num:
        raise MongoDbPatchError(f"Không nhận diện được tháng trong tiêu đề: {month_str!r}")
    return date(int(year_str), month_num, int(day_str)).isoformat()


def parse_release_notes_cves(
    html: str,
    *,
    release_version: str | None = None,
    publish_date: str | None = None,
) -> tuple[str, str, list[str]]:
    """Trích xuất (release_version, publish_date_iso, cve_ids) từ trang Release Notes MongoDB."""
    sections: list[tuple[str, str, list[str]]] = []
    matches = list(_H3_RE.finditer(html))
    for idx, match in enumerate(matches):
        heading_text = _strip_tags(match.group(1))
        hm = _HEADING_VERSION_DATE_RE.match(heading_text)
        if not hm:
            continue
        ver = hm.group("version")
        pub_iso = _parse_heading_date(hm.group("month"), hm.group("day"), hm.group("year"))
        start = match.end()
        nxt_h2 = re.search(r"<h[23][^>]*>", html[start:], re.I)
        end = start + nxt_h2.start() if nxt_h2 else len(html)
        body = html[start:end]
        cves = list(dict.fromkeys(_CVE_RE.findall(body)))
        sections.append((ver, pub_iso, cves))

    if not sections:
        raise MongoDbPatchError("Không tìm thấy mục Patch Releases hợp lệ trên trang Release Notes MongoDB")

    if release_version:
        for ver, pub_iso, cves in sections:
            if ver == release_version:
                if not cves:
                    raise MongoDbPatchError(
                        f"Bản phát hành MongoDB {release_version} ({pub_iso}) không chứa bản vá CVE nào"
                    )
                return ver, pub_iso, cves
        raise MongoDbPatchError(f"Không tìm thấy bản phát hành MongoDB {release_version} trên trang Release Notes")

    if publish_date:
        for ver, pub_iso, cves in sections:
            if pub_iso == publish_date and cves:
                return ver, pub_iso, cves
        raise MongoDbPatchError(f"Không có bản phát hành bảo mật MongoDB nào vào ngày {publish_date}")

    for ver, pub_iso, cves in sections:
        if cves:
            return ver, pub_iso, cves

    raise MongoDbPatchError("Không tìm thấy bản phát hành nào có CVE trên trang Release Notes MongoDB")


def _inclusive_upper_semver(less_than: str) -> str:
    """Chuyển '9.0.7' (lessThan) thành '9.0.6' để hiển thị 'Từ 9.0.0 đến 9.0.6'."""
    parts = less_than.strip().split(".")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        major, minor, patch = int(parts[0]), int(parts[1]), int(parts[2])
        if patch > 0:
            return f"{major}.{minor}.{patch - 1}"
    return f"trước {less_than.strip()}"


def parse_cve_json(payload: Mapping[str, Any]) -> MongoDbCveRecord:  # noqa: C901
    """Chuyển JSON CVE 5.2 từ MITRE API thành MongoDbCveRecord."""
    meta = payload.get("cveMetadata") or {}
    cve_id = str(meta.get("cveId") or "").strip()
    cna = (payload.get("containers") or {}).get("cna") or {}
    title_en = str(cna.get("title") or "").strip()

    descriptions = cna.get("descriptions") or []
    description_en = ""
    for d in descriptions:
        if isinstance(d, Mapping) and d.get("value"):
            description_en = str(d["value"]).strip()
            break

    cwe_id = ""
    for pt in cna.get("problemTypes") or []:
        for desc in (pt.get("descriptions") if isinstance(pt, Mapping) else []) or []:
            if isinstance(desc, Mapping) and desc.get("cweId"):
                cwe_id = str(desc["cweId"]).strip()
                break
        if cwe_id:
            break

    cvss3_score = 0.0
    cvss3_severity = "MEDIUM"
    for metric in cna.get("metrics") or []:
        if isinstance(metric, Mapping) and "cvssV3_1" in metric:
            v3 = metric["cvssV3_1"] or {}
            cvss3_score = float(v3.get("baseScore") or 0.0)
            cvss3_severity = str(v3.get("baseSeverity") or "").strip().upper()
            break

    if not cvss3_severity:
        if cvss3_score >= 9.0:
            cvss3_severity = "CRITICAL"
        elif cvss3_score >= 7.0:
            cvss3_severity = "HIGH"
        elif cvss3_score >= 4.0:
            cvss3_severity = "MEDIUM"
        else:
            cvss3_severity = "LOW"

    severity_vi = _SEVERITY_TO_VI.get(cvss3_severity, "Cao")

    affected_ranges: list[str] = []
    fixed_versions: list[tuple[str, str]] = []
    for aff in cna.get("affected") or []:
        if not isinstance(aff, Mapping):
            continue
        for ver_entry in aff.get("versions") or []:
            if not isinstance(ver_entry, Mapping):
                continue
            if ver_entry.get("status") != "affected":
                continue
            start_ver = str(ver_entry.get("version") or "").strip()
            less_than = str(ver_entry.get("lessThan") or "").strip()
            less_eq = str(ver_entry.get("lessThanOrEqual") or "").strip()
            if start_ver and less_than:
                upper = _inclusive_upper_semver(less_than)
                if upper.startswith("trước "):
                    affected_ranges.append(f"Từ {start_ver} đến {upper}")
                else:
                    affected_ranges.append(f"Từ {start_ver} đến {upper}")
                branch = ".".join(start_ver.split(".")[:2])
                fixed_versions.append((branch, less_than))
            elif start_ver and less_eq:
                affected_ranges.append(f"Từ {start_ver} đến {less_eq}")

    return MongoDbCveRecord(
        cve_id=cve_id,
        title_en=title_en,
        description_en=description_en,
        cvss3_score=cvss3_score,
        cvss3_severity=cvss3_severity,
        severity_vi=severity_vi,
        affected_ranges=affected_ranges,
        fixed_versions=fixed_versions,
        reference_url=f"{CVE_RECORD_URL_BASE}{cve_id}",
        cwe_id=cwe_id,
    )


def fetch_mongodb_release_cves(
    *,
    release_version: str | None = None,
    publish_date: str | None = None,
    release_notes_url: str = DEFAULT_RELEASE_NOTES_URL,
    cache_dir: Path | None = None,
) -> tuple[str, str, list[MongoDbCveRecord]]:
    """Tải trang Release Notes MongoDB và enrich toàn bộ CVE của đợt phát hành qua MITRE API."""
    html_cache = cache_dir / "release-notes-9.0.html" if cache_dir is not None else None
    if html_cache is not None and html_cache.is_file():
        html = html_cache.read_text(encoding="utf-8")
    else:
        resp = requests.get(
            release_notes_url,
            headers={"Accept": "text/html", "User-Agent": "Mozilla/5.0"},
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
        if resp.status_code != 200:
            raise MongoDbPatchError(
                f"Không tải được trang Release Notes MongoDB: HTTP {resp.status_code}"
            )
        html = resp.text
        if html_cache is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            html_cache.write_text(html, encoding="utf-8")

    ver, pub_iso, cve_ids = parse_release_notes_cves(
        html, release_version=release_version, publish_date=publish_date
    )

    records: list[MongoDbCveRecord] = []
    for cve_id in cve_ids:
        cve_cache = cache_dir / f"{cve_id}.json" if cache_dir is not None else None
        if cve_cache is not None and cve_cache.is_file():
            payload = json.loads(cve_cache.read_text(encoding="utf-8"))
        else:
            r = requests.get(
                f"{MITRE_CVE_API_BASE}/{cve_id}",
                headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
            if r.status_code != 200:
                raise MongoDbPatchError(
                    f"Không lấy được dữ liệu MITRE CVE cho {cve_id}: HTTP {r.status_code}"
                )
            payload = r.json()
            if cve_cache is not None:
                cache_dir.mkdir(parents=True, exist_ok=True)
                cve_cache.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
        records.append(parse_cve_json(payload))

    return ver, pub_iso, records


def build_report_data(
    records: list[MongoDbCveRecord],
    *,
    release_version: str,
    publish_date: str,
    report_code: str,
    total_cve_count: int | None = None,
) -> MongoDbPatchReportData:
    """Lọc CVE mức Cao & Nghiêm trọng (CVSS v3.1 >= 7.0) và dựng dữ liệu báo cáo."""
    publish_label = (
        f"{publish_date[8:10]}/{publish_date[5:7]}/{publish_date[:4]}"
        if len(publish_date) >= 10
        else publish_date
    )
    order = {rec.cve_id: idx for idx, rec in enumerate(records)}
    filtered = [
        rec
        for rec in records
        if rec.cvss3_severity in ("CRITICAL", "HIGH") or rec.cvss3_score >= 7.0
    ]
    filtered.sort(key=lambda r: (-r.cvss3_score, order.get(r.cve_id, 0)))

    if not filtered:
        raise MongoDbPatchError(
            f"Bản phát hành MongoDB {release_version} không có CVE nào ở mức Cao hoặc Nghiêm trọng (CVSS v3.1 >= 7.0)"
        )

    has_critical = any(r.cvss3_severity == "CRITICAL" or r.cvss3_score >= 9.0 for r in filtered)
    has_high = any(r.cvss3_severity == "HIGH" or (7.0 <= r.cvss3_score < 9.0) for r in filtered)

    fixed_by_branch: OrderedDict[str, str] = OrderedDict()
    for rec in filtered:
        for branch, fix_ver in rec.fixed_versions:
            fixed_by_branch.setdefault(branch, fix_ver)

    fixed_version_bullets = [
        f"Từ {fix_ver} trở lên" for fix_ver in fixed_by_branch.values()
    ]
    if not fixed_version_bullets:
        fixed_version_bullets = [f"Từ {release_version} trở lên"]

    default_summary_impact = (
        "thực thi mã từ xa, leo thang đặc quyền hoặc gây từ chối dịch vụ trên hệ thống nạn nhân"
    )

    table_rows = [
        {
            "cve_id": rec.cve_id,
            "severity_vi": rec.severity_vi,
            "ten_lo_hong": f"Lỗ hổng bảo mật trên MongoDB Server ({rec.cve_id}).",
            "mo_ta": rec.description_en,
            "affected_product": "MongoDB Server:",
            "affected_ranges": list(rec.affected_ranges),
            "reference_url": rec.reference_url,
        }
        for rec in filtered
    ]

    return MongoDbPatchReportData(
        release_version=release_version,
        publish_date=publish_date,
        publish_label=publish_label,
        report_code=report_code,
        title=f"[{report_code}] Cảnh báo nhanh về các lỗ hổng mới trên MongoDB",
        total_cve_count=total_cve_count if total_cve_count is not None else len(records),
        filtered_count=len(filtered),
        has_critical=has_critical,
        has_high=has_high,
        summary_impact=default_summary_impact,
        cve_records=filtered,
        table_rows=table_rows,
        fixed_version_bullets=fixed_version_bullets,
    )
