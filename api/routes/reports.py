"""Report generation and drafting routes for MBI API."""

from __future__ import annotations

import asyncio
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse

from ui._lib.report_generator.advisory_resolver import (
    AdvisoryResolveError,
    build_vendor_patch_spec,
    resolve_advisory_bundle,
)
from ui._lib.report_generator.ai_adapters import (
    get_available_drafting_adapter,
)
from ui._lib.report_generator.contracts import (
    CveItem,
    ExtractedImage,
    MalwareReportData,
    ScrapedArticle,
    Severity,
    VersionGroup,
    VulnerabilityReportData,
)
from ui._lib.report_generator.docx_renderer import (
    render_malware_report,
    render_vulnerability_report,
    sanitize_filename,
)
from ui._lib.report_generator.fortinet_patch import (
    FortinetPatchError,
    FortinetPatchReportData,
    fetch_psirt_advisories,
)
from ui._lib.report_generator.fortinet_patch import (
    build_report_data as build_fortinet_report_data,
)
from ui._lib.report_generator.fortinet_patch_docx import render_fortinet_patch_report
from ui._lib.report_generator.iocs_processor import lookup_iocs_virustotal
from ui._lib.report_generator.mongodb_patch import (
    MongoDbPatchError,
    MongoDbPatchReportData,
    fetch_mongodb_release_cves,
)
from ui._lib.report_generator.mongodb_patch import (
    build_report_data as build_mongodb_report_data,
)
from ui._lib.report_generator.mongodb_patch_docx import render_mongodb_patch_report
from ui._lib.report_generator.patch_tuesday import (
    PatchTuesdayError,
    PatchTuesdayReportData,
    build_report_data,
    fetch_affected_products,
    fetch_sug_vulnerabilities,
)
from ui._lib.report_generator.patch_tuesday_docx import render_patch_tuesday_report
from ui._lib.report_generator.sentence_builder import QUALIFIER_SENTENCES
from ui._lib.report_generator.vendor_patch_docx import render_vendor_patch_report
from ui._lib.report_generator.web_scraper import scrape_article

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_TEMPLATES_DIR = _PROJECT_ROOT / "templates" / "reports"


def _text_value(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _text_list(value: Any) -> list[str]:
    return [item.strip() for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


async def scrape_content(request: Request) -> JSONResponse:
    """Scrape article content from URL or raw text."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)

    url = _text_value(body.get("url"))
    text = _text_value(body.get("text"))

    if url:
        article = await asyncio.to_thread(scrape_article, url, is_url=True)
    elif text:
        article = await asyncio.to_thread(scrape_article, text, is_url=False)
    else:
        return JSONResponse({"error": "Either 'url' or 'text' is required"}, status_code=400)

    if article.error or not article.raw_text.strip():
        return JSONResponse(
            {
                "error": article.error or "Không trích xuất được nội dung bài viết",
                "url": article.url,
                "title": article.title,
                "fetched_via": article.fetched_via,
            },
            status_code=422,
        )

    images_data = [
        {
            "url": img.url,
            "local_path": img.local_path,
            "alt_text": img.alt_text,
            "width": img.width,
            "height": img.height,
        }
        for img in article.images
    ]

    return JSONResponse(
        {
            "url": article.url,
            "title": article.title,
            "raw_text": article.raw_text,
            "paragraphs": article.paragraphs,
            "images": images_data,
            "fetched_via": article.fetched_via,
        }
    )



async def _draft_vulnerability_report(
    adapter: Any,
    article: ScrapedArticle,
    *,
    severity: Severity,
    qualifier_sentence: str,
    date_str: str,
    report_prefix: str,
    profile_id: str,
) -> Any:
    try:
        return await adapter.draft_vulnerability(
            article,
            severity=severity,
            qualifier_sentence=qualifier_sentence,
            date_str=date_str,
            report_prefix=report_prefix,
            profile_id=profile_id,
        )
    except TypeError as te:
        if "profile_id" in str(te):
            return await adapter.draft_vulnerability(
                article,
                severity=severity,
                qualifier_sentence=qualifier_sentence,
                date_str=date_str,
                report_prefix=report_prefix,
            )
        raise


async def _draft_malware_report(
    adapter: Any,
    article: ScrapedArticle,
    *,
    severity: Severity,
    qualifier_sentence: str,
    date_str: str,
    report_prefix: str,
    profile_id: str,
) -> Any:
    try:
        return await adapter.draft_malware(
            article,
            severity=severity,
            date_str=date_str,
            report_prefix=report_prefix,
            profile_id=profile_id,
        )
    except TypeError as te:
        if "profile_id" in str(te):
            return await adapter.draft_malware(
                article,
                severity=severity,
                date_str=date_str,
                report_prefix=report_prefix,
            )
        raise


DRAFT_DISPATCH: dict[str, Any] = {
    "vulnerability": _draft_vulnerability_report,
    "malware": _draft_malware_report,
}


def register_draft_handler(report_type: str, handler: Any) -> None:
    """Allow registering new report drafting handlers dynamically."""
    DRAFT_DISPATCH[report_type.lower()] = handler


def _render_patch_tuesday_report_file(
    data_dict: dict[str, Any],
    temp_dir: Path,
) -> tuple[Path | None, str | None, JSONResponse | None]:
    template_path = _TEMPLATES_DIR / "patch_tuesday_template.docx"
    if not template_path.exists():
        return None, None, JSONResponse({"error": "Patch Tuesday template not found"}, status_code=500)

    data = PatchTuesdayReportData(
        month_id=_text_value(data_dict.get("month_id")) or "2026-Unknown",
        month_label=_text_value(data_dict.get("month_label")) or "",
        report_code=_text_value(data_dict.get("report_code")) or "",
        title=_text_value(data_dict.get("title")) or "",
        total_count=int(data_dict.get("total_count") or 0),
        breakdown=[(str(label), int(count)) for label, count in data_dict.get("breakdown", [])],
        disclosed=[str(c) for c in data_dict.get("disclosed", [])],
        exploited=[str(c) for c in data_dict.get("exploited", [])],
        table_rows=[tuple(str(cell) for cell in row) for row in data_dict.get("table_rows", [])],
    )
    deep_dives = [d for d in data_dict.get("deep_dives", []) if isinstance(d, dict)]

    out_file = temp_dir / sanitize_filename(
        f"{data.report_code}_Patch_Tuesday_thang_{data.month_label.replace('/', '-')}".strip("_")
        or "patch_tuesday_report"
    )
    out_file = out_file.with_suffix(".docx")
    render_patch_tuesday_report(data, deep_dives, template_path, out_file)
    return out_file, out_file.stem, None

def _render_fortinet_patch_report_file(
    data_dict: dict[str, Any],
    temp_dir: Path,
) -> tuple[Path | None, str | None, JSONResponse | None]:
    template_path = _TEMPLATES_DIR / "patch_tuesday_template.docx"
    if not template_path.exists():
        return None, None, JSONResponse({"error": "Patch Tuesday template not found"}, status_code=500)

    data = FortinetPatchReportData(
        publish_date=_text_value(data_dict.get("publish_date")) or "",
        publish_label=_text_value(data_dict.get("publish_label")) or "",
        report_code=_text_value(data_dict.get("report_code")) or "",
        title=_text_value(data_dict.get("title")) or "",
        total_count=int(data_dict.get("total_count") or 0),
        severity_counts=[(str(label), int(count)) for label, count in data_dict.get("severity_counts", [])],
        exploited=[str(c) for c in data_dict.get("exploited", [])],
        table_rows=[tuple(str(cell) for cell in row) for row in data_dict.get("table_rows", [])],
    )
    deep_dives = [d for d in data_dict.get("deep_dives", []) if isinstance(d, dict)]

    out_file = temp_dir / sanitize_filename(
        f"{data.report_code}_Fortinet_PSIRT_{data.publish_label.replace('/', '-')}".strip("_")
        or "fortinet_patch_report"
    )
    out_file = out_file.with_suffix(".docx")
    render_fortinet_patch_report(data, deep_dives, template_path, out_file)
    return out_file, out_file.stem, None


def _render_mongodb_patch_report_file(
    data_dict: dict[str, Any],
    temp_dir: Path,
) -> tuple[Path | None, str | None, JSONResponse | None]:
    template_path = _TEMPLATES_DIR / "quick_alert_template.docx"
    if not template_path.exists():
        return None, None, JSONResponse({"error": "Quick Alert template not found"}, status_code=500)

    data = MongoDbPatchReportData(
        release_version=_text_value(data_dict.get("release_version")) or "",
        publish_date=_text_value(data_dict.get("publish_date")) or "",
        publish_label=_text_value(data_dict.get("publish_label")) or "",
        report_code=_text_value(data_dict.get("report_code")) or "",
        title=_text_value(data_dict.get("title")) or "",
        total_cve_count=int(data_dict.get("total_cve_count") or 0),
        filtered_count=int(data_dict.get("filtered_count") or 0),
        has_critical=bool(data_dict.get("has_critical", True)),
        has_high=bool(data_dict.get("has_high", True)),
        summary_impact=_text_value(data_dict.get("summary_impact")) or "",
        table_rows=[r for r in data_dict.get("table_rows", []) if isinstance(r, dict)],
        fixed_version_bullets=[str(b) for b in data_dict.get("fixed_version_bullets", [])],
    )
    drafted = data_dict.get("drafted") if isinstance(data_dict.get("drafted"), dict) else None

    out_file = temp_dir / sanitize_filename(
        f"{data.report_code}_Canh_bao_nhanh_MongoDB_{data.release_version}".strip("_")
        or "mongodb_patch_report"
    )
    out_file = out_file.with_suffix(".docx")
    render_mongodb_patch_report(data, drafted, template_path, out_file)
    return out_file, out_file.stem, None


def _render_vulnerability_report_file(
    data_dict: dict[str, Any],
    temp_dir: Path,
) -> tuple[Path | None, str | None, JSONResponse | None]:
    template_path = _TEMPLATES_DIR / "flaw_template.docx"
    if not template_path.exists():
        return None, None, JSONResponse({"error": "Vulnerability template not found"}, status_code=500)

    sev_str = data_dict.get("severity", Severity.CRITICAL.value)
    try:
        sev = Severity(sev_str)
    except ValueError:
        sev = Severity.CRITICAL

    cve_items = [
        CveItem(
            cve_id=c.get("cve_id", ""),
            name=c.get("name", ""),
            product=c.get("product", ""),
            cvss=c.get("cvss", ""),
            detail_paragraphs=c.get("detail_paragraphs", []),
            attack_scenarios=c.get("attack_scenarios", []),
        )
        for c in data_dict.get("cve_list", [])
        if isinstance(c, dict)
    ]

    vuln_data = VulnerabilityReportData(
        report_id=data_dict.get("report_id", ""),
        date_str=data_dict.get("date_str", ""),
        title=data_dict.get("title", "Cảnh báo lỗ hổng bảo mật"),
        severity=sev,
        products=data_dict.get("products", ""),
        summary=data_dict.get("summary", ""),
        qualifier_sentence=data_dict.get("qualifier_sentence", ""),
        cve_list=cve_items,
        conditions_list=data_dict.get("conditions_list", []),
        affected_versions=[
            VersionGroup(str(group.get("product", "")), list(group.get("versions", [])))
            for group in data_dict.get("affected_versions", [])
            if isinstance(group, dict)
        ],
        fixed_versions=[
            VersionGroup(str(group.get("product", "")), list(group.get("versions", [])))
            for group in data_dict.get("fixed_versions", [])
            if isinstance(group, dict)
        ],
        versions_list=data_dict.get("versions_list", []),
        recommendations_list=data_dict.get("recommendations_list", []),
        reference_urls=data_dict.get("reference_urls", []),
    )

    filename = sanitize_filename(
        f"{vuln_data.report_id}_{vuln_data.title}".strip("_") or "vulnerability_report"
    )
    out_file = temp_dir / f"{filename}.docx"
    render_vulnerability_report(vuln_data, template_path, out_file)
    return out_file, filename, None


def _render_malware_report_file(
    data_dict: dict[str, Any],
    temp_dir: Path,
) -> tuple[Path | None, str | None, JSONResponse | None]:
    template_path = _TEMPLATES_DIR / "malware_template.docx"
    if not template_path.exists():
        return None, None, JSONResponse({"error": "Malware template not found"}, status_code=500)

    sev_str = data_dict.get("severity", Severity.CRITICAL.value)
    try:
        sev = Severity(sev_str)
    except ValueError:
        sev = Severity.CRITICAL

    raw_assignments = data_dict.get("image_assignments", {})
    assignments: dict[int, str] = {}
    if isinstance(raw_assignments, dict):
        for k, v in raw_assignments.items():
            try:
                assignments[int(k)] = str(v)
            except (ValueError, TypeError):
                pass

    malware_data = MalwareReportData(
        report_id=data_dict.get("report_id", ""),
        date_str=data_dict.get("date_str", ""),
        name=data_dict.get("name", "Mã độc mới"),
        severity=sev,
        summary=data_dict.get("summary", ""),
        default_malware_sentence=data_dict.get(
            "default_malware_sentence",
            "Sau khi xâm nhập vào hệ thống nạn nhân, mã độc thu thập thông tin nhạy cảm và thực hiện nhiều hành động độc hại khác.",
        ),
        region=data_dict.get("region", "Toàn cầu"),
        analysis_paragraphs=data_dict.get("analysis_paragraphs", []),
        md5_list=data_dict.get("md5_list", []),
        sha1_list=data_dict.get("sha1_list", []),
        sha256_list=data_dict.get("sha256_list", []),
        domains_list=data_dict.get("domains_list", []),
        ips_list=data_dict.get("ips_list", []),
        package_names_list=data_dict.get("package_names_list", []),
        is_android_malware=bool(data_dict.get("is_android_malware", False)),
        recommendations=data_dict.get("recommendations", ""),
        image_assignments=assignments,
    )

    filename = sanitize_filename(
        f"{malware_data.report_id}_{malware_data.name}".strip("_") or "malware_report"
    )
    out_file = temp_dir / f"{filename}.docx"
    render_malware_report(malware_data, template_path, out_file)
    return out_file, filename, None


def _render_vendor_patch_report_file(
    data_dict: dict[str, Any],
    temp_dir: Path,
) -> tuple[Path | None, str | None, JSONResponse | None]:
    template_path = _TEMPLATES_DIR / "mti_patch_template.docx"
    if not template_path.exists():
        return None, None, JSONResponse({"error": "Vendor Patch template not found"}, status_code=500)

    raw_name = _text_value(data_dict.get("output_filename")) or _text_value(data_dict.get("title")) or "vendor_patch_report"
    stem = sanitize_filename(raw_name.removesuffix(".docx")) or "vendor_patch_report"
    out_file = temp_dir / f"{stem}.docx"
    render_vendor_patch_report(data_dict, template_path, out_file)
    return out_file, out_file.stem, None


RENDER_DISPATCH: dict[str, Any] = {
    "vulnerability": _render_vulnerability_report_file,
    "malware": _render_malware_report_file,
    "patch_tuesday": _render_patch_tuesday_report_file,
    "fortinet_patch": _render_fortinet_patch_report_file,
    "mongodb_patch": _render_mongodb_patch_report_file,
    "vendor_patch": _render_vendor_patch_report_file,
}


def register_render_handler(report_type: str, handler: Any) -> None:
    """Allow registering new report rendering handlers dynamically."""
    RENDER_DISPATCH[report_type.lower()] = handler


async def _draft_patch_tuesday_report(body: dict[str, Any], *, profile_id: str) -> JSONResponse:
    """Draft report patch tuesday: MSRC SUG -> dữ liệu chu kỳ -> LLM deep-dive."""
    from datetime import datetime

    month_id = _text_value(body.get("month_id"))
    if not month_id:
        return JSONResponse({"error": "patch_tuesday cần 'month_id' (dạng YYYY-Mon, ví dụ 2026-Oct)"}, status_code=400)

    deep_dive_ids = _text_list(body.get("deep_dive_ids"))
    now = datetime.now()
    report_code = _text_value(body.get("report_code")) or f"MTI-{now:%d%m%Y}01"

    try:
        rows = await asyncio.to_thread(fetch_sug_vulnerabilities, month_id)
        affected: dict[str, list[str]] = {}
        if deep_dive_ids:
            # byMonth/vulnerability không chứa sản phẩm; không запрос riêng thì
            # deep-dive thiếu mục "Phiên bản bị ảnh hưởng" trong báo cáo.
            affected = await asyncio.to_thread(fetch_affected_products, month_id, deep_dive_ids)
        report = build_report_data(
            rows, month_id=month_id, report_code=report_code,
            deep_dive_ids=deep_dive_ids, affected_products=affected,
        )
    except PatchTuesdayError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)

    adapter = get_available_drafting_adapter(profile_id=profile_id)
    try:
        deep_dives = await adapter.draft_patch_tuesday(report.deep_dive_evidence, profile_id=profile_id)
    except Exception as exc:
        return JSONResponse({"error": f"Drafting failed: {exc}"}, status_code=500)

    payload = asdict(report)
    payload["deep_dives"] = deep_dives
    return JSONResponse({"type": "patch_tuesday", "report": payload})


async def _draft_fortinet_patch_report(body: dict[str, Any], *, profile_id: str) -> JSONResponse:
    """Draft report Fortinet PSIRT: FortiGuard PSIRT -> advisory ngày công bố -> LLM deep-dive Critical."""
    from datetime import datetime

    publish_date = _text_value(body.get("publish_date"))
    if not publish_date:
        return JSONResponse(
            {"error": "fortinet_patch cần 'publish_date' (dạng YYYY-MM-DD của đợt PSIRT, ví dụ 2026-11-10)"},
            status_code=400,
        )

    now = datetime.now()
    report_code = _text_value(body.get("report_code")) or f"MTI-{now:%d%m%Y}01"

    try:
        advisories = await asyncio.to_thread(fetch_psirt_advisories, publish_date)
        report = build_fortinet_report_data(advisories, publish_date=publish_date, report_code=report_code)
    except FortinetPatchError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    except ValueError as exc:
        return JSONResponse({"error": f"publish_date không hợp lệ: {exc}"}, status_code=400)

    adapter = get_available_drafting_adapter(profile_id=profile_id)
    try:
        deep_dives = await adapter.draft_fortinet_patch(report.deep_dive_evidence, profile_id=profile_id)
    except Exception as exc:
        return JSONResponse({"error": f"Drafting failed: {exc}"}, status_code=500)

    payload = asdict(report)
    payload["deep_dives"] = deep_dives
    return JSONResponse({"type": "fortinet_patch", "report": payload})


async def _draft_mongodb_patch_report(body: dict[str, Any], *, profile_id: str) -> JSONResponse:
    """Draft report MongoDB Quick Alert: Release Notes 9.0 + MITRE CVE -> lọc High/Critical -> LLM mô tả."""
    from datetime import datetime

    release_version = _text_value(body.get("release_version")) or None
    publish_date = _text_value(body.get("publish_date")) or None
    now = datetime.now()
    report_code = _text_value(body.get("report_code")) or f"MTI-{now:%d%m%Y}01"

    try:
        ver, pub_iso, records = await asyncio.to_thread(
            fetch_mongodb_release_cves,
            release_version=release_version,
            publish_date=publish_date,
        )
        report = build_mongodb_report_data(
            records,
            release_version=ver,
            publish_date=pub_iso,
            report_code=report_code,
        )
    except MongoDbPatchError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)

    adapter = get_available_drafting_adapter(profile_id=profile_id)
    try:
        drafted = await adapter.draft_mongodb_patch(report.cve_records, profile_id=profile_id)
    except Exception as exc:
        return JSONResponse({"error": f"Drafting failed: {exc}"}, status_code=500)

    if isinstance(drafted, dict):
        if drafted.get("summary_impact"):
            report.summary_impact = str(drafted["summary_impact"]).strip()
        by_cve = {str(item.get("cve_id")): item for item in drafted.get("items", []) if isinstance(item, dict)}
        for row in report.table_rows:
            d_item = by_cve.get(str(row.get("cve_id")), {})
            if d_item.get("ten_lo_hong"):
                row["ten_lo_hong"] = str(d_item["ten_lo_hong"])
            if d_item.get("mo_ta"):
                row["mo_ta"] = str(d_item["mo_ta"])

    payload = asdict(report)
    payload["drafted"] = drafted
    return JSONResponse({"type": "mongodb_patch", "report": payload})


def _parse_delimited_items(value: Any, *, split_commas: bool = False) -> list[str]:
    if isinstance(value, list):
        raw_parts = [str(item) for item in value]
    elif isinstance(value, str):
        pattern = r"[\n,]+" if split_commas else r"\n+"
        import re as _re

        raw_parts = _re.split(pattern, value)
    else:
        raw_parts = []
    return list(dict.fromkeys(part.strip() for part in raw_parts if part.strip()))


async def _draft_vendor_patch_report(body: dict[str, Any], *, profile_id: str) -> JSONResponse:
    """Draft báo cáo bản vá đa hãng chuẩn Patch Tuesday (1-Click Seed -> Nguồn chính thống -> DOCX spec)."""
    from datetime import datetime

    urls = _parse_delimited_items(body.get("urls"))
    single_url = _text_value(body.get("url"))
    if single_url and single_url not in urls:
        urls.insert(0, single_url)

    extra_cves = _parse_delimited_items(body.get("extra_cves"), split_commas=True)
    deep_dive_ids = _parse_delimited_items(body.get("deep_dive_ids"), split_commas=True)
    raw_text = _text_value(body.get("text"))
    if not urls and not extra_cves and not deep_dive_ids and not raw_text:
        return JSONResponse(
            {"error": "vendor_patch cần ít nhất một URL bài viết/advisory hoặc mã CVE."},
            status_code=400,
        )

    now = datetime.now()
    report_code = _text_value(body.get("report_code")) or f"MTI-{now:%d%m%Y}01"
    try:
        max_detailed = max(1, min(20, int(body.get("max_detailed") or 5)))
    except (ValueError, TypeError):
        max_detailed = 5

    try:
        bundle = await asyncio.to_thread(
            resolve_advisory_bundle,
            urls,
            extra_cves=extra_cves,
            deep_dive_ids=deep_dive_ids or None,
            raw_text=raw_text,
            max_detailed=max_detailed,
        )
    except AdvisoryResolveError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)

    adapter = get_available_drafting_adapter(profile_id=profile_id)
    try:
        drafted = await adapter.draft_vendor_patch(bundle, profile_id=profile_id)
    except Exception as exc:
        return JSONResponse({"error": f"Drafting failed: {exc}"}, status_code=500)

    spec = build_vendor_patch_spec(bundle, report_code=report_code, drafted=drafted)
    return JSONResponse({"type": "vendor_patch", "report": spec})


async def draft_report(request: Request) -> JSONResponse:  # noqa: C901
    """Use configured LLM adapter to draft structured report data."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)

    report_type = _text_value(body.get("type", "vulnerability")).lower()
    url = _text_value(body.get("url"))
    raw_text = _text_value(body.get("text"))
    title = _text_value(body.get("title"))
    profile_id = _text_value(body.get("profile_id")) or "mti"
    source_urls = _text_list(body.get("source_urls"))

    if report_type == "patch_tuesday":
        return await _draft_patch_tuesday_report(body, profile_id=profile_id)

    if report_type == "fortinet_patch":
        return await _draft_fortinet_patch_report(body, profile_id=profile_id)

    if report_type == "mongodb_patch":
        return await _draft_mongodb_patch_report(body, profile_id=profile_id)

    if report_type == "vendor_patch":
        return await _draft_vendor_patch_report(body, profile_id=profile_id)

    supplied_images: list[ExtractedImage] = []
    if isinstance(body.get("images"), list):
        for img_item in body["images"]:
            if isinstance(img_item, dict) and _text_value(img_item.get("local_path")):
                supplied_images.append(
                    ExtractedImage(
                        url=_text_value(img_item.get("url")),
                        local_path=_text_value(img_item.get("local_path")),
                        alt_text=_text_value(img_item.get("alt_text")),
                        width=int(img_item.get("width") or 0),
                        height=int(img_item.get("height") or 0),
                    )
                )

    if raw_text:
        article = ScrapedArticle(
            url=url,
            title=title or "Báo cáo phân tích kỹ thuật",
            raw_text=raw_text,
            paragraphs=[p.strip() for p in raw_text.split("\n\n") if p.strip()],
            images=supplied_images,
        )
    elif url:
        article = await asyncio.to_thread(scrape_article, url, is_url=True)
        if article.error or not article.raw_text.strip():
            return JSONResponse(
                {
                    "error": article.error or "Không trích xuất được nội dung bài viết",
                    "url": article.url,
                    "title": article.title,
                },
                status_code=422,
            )
        if title:
            article.title = title
    else:
        return JSONResponse({"error": "Either 'url' or 'text' is required"}, status_code=422)

    from datetime import datetime

    sev_str = body.get("severity", Severity.CRITICAL.value)
    try:
        sev_enum = Severity(sev_str)
    except ValueError:
        sev_enum = Severity.CRITICAL

    now = datetime.now()
    date_str = _text_value(body.get("date_str")) or f"ngày {now.day:02d} tháng {now.month:02d} năm {now.year}"
    report_prefix = profile_id.upper()
    report_id = _text_value(body.get("report_id")) or f"{report_prefix}-{now:%d%m%Y}01"
    report_date_code = f"{now:%d%m%Y}01"
    qualifier_sentence = _text_value(body.get("qualifier_sentence"))
    if qualifier_sentence not in QUALIFIER_SENTENCES:
        qualifier_sentence = ""

    adapter_pref = _text_value(body.get("adapter")) or None
    adapter = get_available_drafting_adapter(profile_id=profile_id, adapter_name=adapter_pref)

    draft_handler = DRAFT_DISPATCH.get(report_type)
    if not draft_handler:
        supported = ", ".join(sorted(DRAFT_DISPATCH.keys()))
        return JSONResponse(
            {"error": f"Unsupported report type: {report_type!r}. Supported types: [{supported}]"},
            status_code=400,
        )

    try:
        result = await draft_handler(
            adapter,
            article,
            severity=sev_enum,
            qualifier_sentence=qualifier_sentence,
            date_str=report_date_code,
            report_prefix=report_prefix,
            profile_id=profile_id,
        )
        result.report_id = report_id
        result.date_str = date_str
        if hasattr(result, "reference_urls") and source_urls:
            result.reference_urls = list(dict.fromkeys((*source_urls, *result.reference_urls)))

        # Convert dataclass to dict
        data = asdict(result)
        # Convert Enum values to string
        if "severity" in data and isinstance(data["severity"], Severity):
            data["severity"] = data["severity"].value
        elif "severity" in data and hasattr(data["severity"], "value"):
            data["severity"] = data["severity"].value

        return JSONResponse({"type": report_type, "report": data})
    except Exception as exc:
        return JSONResponse({"error": f"Drafting failed: {exc}"}, status_code=500)


async def render_report(request: Request) -> Any:
    """Render DOCX report from structured data and return file download."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    report_type = body.get("type", "vulnerability").lower()
    data_dict = body.get("data", {})

    temp_dir = Path(tempfile.mkdtemp(prefix="mbi-render-"))

    render_handler = RENDER_DISPATCH.get(report_type)
    if not render_handler:
        supported = ", ".join(sorted(RENDER_DISPATCH.keys()))
        return JSONResponse(
            {"error": f"Unsupported report type: {report_type!r}. Supported types: [{supported}]"},
            status_code=400,
        )

    out_file, filename, error_resp = render_handler(data_dict, temp_dir)
    if error_resp is not None:
        return error_resp

    return FileResponse(
        str(out_file),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"{filename}.docx",
    )

async def vt_lookup_iocs(request: Request) -> JSONResponse:
    """Resolve complete hashes, C2 verdicts, and Android package names via VirusTotal."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    raw_indicators = _parse_delimited_items(body.get("indicators"), split_commas=True)
    md5_list = _text_list(body.get("md5_list"))
    sha1_list = _text_list(body.get("sha1_list"))
    sha256_list = _text_list(body.get("sha256_list"))
    domains_list = _text_list(body.get("domains_list"))
    ips_list = _text_list(body.get("ips_list"))
    package_names_list = _text_list(body.get("package_names_list"))
    is_android = bool(body.get("is_android", False))
    try:
        limit = max(1, min(int(body.get("limit") or 15), 50))
    except (TypeError, ValueError):
        limit = 15

    if not any((raw_indicators, md5_list, sha1_list, sha256_list, domains_list, ips_list)):
        return JSONResponse(
            {"error": "Cần ít nhất một hash (MD5/SHA1/SHA256), IP hoặc domain để tra cứu VirusTotal."},
            status_code=400,
        )

    result = await asyncio.to_thread(
        lookup_iocs_virustotal,
        raw_indicators=raw_indicators,
        md5_list=md5_list,
        sha1_list=sha1_list,
        sha256_list=sha256_list,
        domains_list=domains_list,
        ips_list=ips_list,
        package_names_list=package_names_list,
        is_android=is_android,
        limit=limit,
    )
    return JSONResponse(result)


async def list_profile_reports(request: Request) -> JSONResponse:
    """List generated reports for a specific profile."""
    from mbi.configuration.loader import read_profile_section

    profile_id = request.path_params["profile_id"]
    profile_dir = _PROJECT_ROOT / "config" / "profiles" / profile_id
    runtime = read_profile_section(profile_dir, "runtime")
    r_val = runtime.get("report_directory")
    reports_dir = Path(r_val) if isinstance(r_val, str) and r_val else None
    if reports_dir and not reports_dir.is_absolute():
        reports_dir = _PROJECT_ROOT / reports_dir
    if not reports_dir or not reports_dir.is_dir():
        data_reports = _PROJECT_ROOT / "data" / profile_id / "reports"
        reports_dir = data_reports if data_reports.is_dir() else (_PROJECT_ROOT / "reports" / profile_id)

    reports = []
    if reports_dir.is_dir():
        for doc in sorted(
            reports_dir.iterdir(),
            key=lambda p: p.stat().st_mtime if p.is_file() else 0,
            reverse=True,
        ):
            if doc.is_file() and doc.suffix.lower() in [".md", ".docx", ".pdf"]:
                reports.append({
                    "filename": doc.name,
                    "path": str(doc),
                    "size": doc.stat().st_size,
                    "modified": doc.stat().st_mtime,
                })
    return JSONResponse({"profile_id": profile_id, "reports": reports})
