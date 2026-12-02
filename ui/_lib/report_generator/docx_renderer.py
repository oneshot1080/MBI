"""Docx rendering engine for vulnerability and malware alert reports."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from docx import Document
from docx.image.exceptions import UnrecognizedImageError
from docx.image.image import Image as DocxImage
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from docxtpl import DocxTemplate, InlineImage
from PIL import Image as PillowImage

from ui._lib.report_generator.contracts import (
    MalwareReportData,
    VersionGroup,
    VulnerabilityReportData,
)
from ui._lib.report_generator.iocs_processor import is_android_malware_text
from ui._lib.report_generator.sentence_builder import canonicalize_security_terms

ANDROID_PACKAGE_FALLBACK = "Chưa ghi nhận (cần bổ sung từ mẫu APK / VirusTotal)"


def _normalize_image_for_docx(path: str) -> str:
    """Ensure image is compatible with python-docx, converting webp/jfif if needed."""
    try:
        DocxImage.from_file(path)
        return path
    except (UnrecognizedImageError, Exception):
        normalized_path = path + ".docx.png"
        try:
            with PillowImage.open(path) as im:
                im.convert("RGB").save(normalized_path, "PNG")
            DocxImage.from_file(normalized_path)
            return normalized_path
        except Exception:
            return path


def sanitize_filename(filename: str, max_bytes: int = 240) -> str:
    """Remove unsafe characters for file systems and cap UTF-8 byte length."""
    cleaned = re.sub(r'[\\/*?:"<>|]', "_", filename).strip()
    if len(cleaned.encode("utf-8")) <= max_bytes:
        return cleaned
    stem, ext = os.path.splitext(cleaned)
    ext_bytes = len(ext.encode("utf-8"))
    budget = max(32, max_bytes - ext_bytes)
    while len(stem.encode("utf-8")) > budget and stem:
        stem = stem[:-1].rstrip()
    return f"{stem}{ext}"


def _version_groups(groups: list[VersionGroup], fallback_product: str, fallback_versions: list[str]) -> list[dict[str, object]]:
    if groups:
        return [
            {"product": group.product, "versions": group.versions}
            for group in groups
            if group.product and group.versions
        ]
    if fallback_versions:
        return [{"product": fallback_product, "versions": fallback_versions}]
    return []


_PPR_TAG_PRIORITY: dict[str, int] = {
    qn(f"w:{tag}"): idx
    for idx, tag in enumerate(
        (
            "pStyle",
            "keepNext",
            "keepLines",
            "pageBreakBefore",
            "framePr",
            "widowControl",
            "numPr",
            "suppressLineNumbers",
            "pBdr",
            "shd",
            "tabs",
            "suppressAutoHyphens",
            "kinsoku",
            "wordWrap",
            "overflowPunct",
            "topLinePunct",
            "autoSpaceDE",
            "autoSpaceDN",
            "bidi",
            "adjustRightInd",
            "snapToGrid",
            "spacing",
            "ind",
            "contextualSpacing",
            "mirrorIndents",
            "suppressOverlap",
            "jc",
            "textDirection",
            "textAlignment",
            "textboxTightWrap",
            "outlineLvl",
            "divId",
            "cnfStyle",
            "rPr",
            "sectPr",
            "pPrChange",
        )
    )
}


def _normalize_ppr_order(p_pr: Any) -> None:
    """Reorder direct children of <w:pPr> to comply with ECMA-376 CT_PPr order."""
    children = list(p_pr)
    ranks = [_PPR_TAG_PRIORITY.get(child.tag, len(_PPR_TAG_PRIORITY)) for child in children]
    if ranks == sorted(ranks):
        return
    for _, child in sorted(zip(ranks, children), key=lambda item: item[0]):
        p_pr.append(child)


def _set_paragraph_justified(paragraph: Any) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    jc = p_pr.find(qn("w:jc"))
    if jc is None:
        jc = OxmlElement("w:jc")
        p_pr.append(jc)
    jc.set(qn("w:val"), "both")
    _normalize_ppr_order(p_pr)


def _ensure_zero_paragraph_spacing(p_pr: Any, *, clear_autospacing: bool = False) -> None:
    spacing = p_pr.find(qn("w:spacing"))
    if spacing is None:
        spacing = OxmlElement("w:spacing")
        p_pr.append(spacing)
    spacing.set(qn("w:before"), "0")
    spacing.set(qn("w:after"), "0")
    if clear_autospacing:
        spacing.set(qn("w:beforeAutospacing"), "0")
        spacing.set(qn("w:afterAutospacing"), "0")
    _normalize_ppr_order(p_pr)


def _format_cvss_lines(document: Any, qualifier_sentence: str = "") -> None:
    qual_clean = qualifier_sentence.strip()
    for paragraph in document.paragraphs:
        txt = paragraph.text.strip()
        if txt:
            _set_paragraph_justified(paragraph)
        elif paragraph._p.pPr is not None:
            _normalize_ppr_order(paragraph._p.pPr)

        p_pr_existing = paragraph._p.pPr
        if p_pr_existing is not None:
            p_style = p_pr_existing.find(qn("w:pStyle"))
            style_id = p_style.get(qn("w:val")) if p_style is not None else None
            if style_id == "NormalWeb":
                _ensure_zero_paragraph_spacing(p_pr_existing, clear_autospacing=True)
            elif style_id == "ListParagraph":
                _ensure_zero_paragraph_spacing(p_pr_existing)

        if paragraph.text.startswith("Điểm CVSS:"):
            for run in paragraph.runs:
                run.bold = True
                run.font.color.rgb = RGBColor(0xFF, 0x00, 0x00)
        elif qual_clean and txt == qual_clean:
            p_pr = paragraph._p.get_or_add_pPr()
            ind = p_pr.find(qn("w:ind"))
            if ind is None:
                ind = OxmlElement("w:ind")
                p_pr.append(ind)
            ind.set(qn("w:firstLine"), "567")
            _normalize_ppr_order(p_pr)
            for run in paragraph.runs:
                run.bold = False
                run.font.color.rgb = RGBColor(0xFF, 0x00, 0x00)


def _convert_reference_urls_to_hyperlinks(document: Any, reference_urls: list[str]) -> None:
    """Convert URL paragraphs under 'Tham khảo tại:' into clickable Word hyperlinks."""
    ref_set = {u.strip() for u in reference_urls if isinstance(u, str) and u.strip()}
    in_references = False
    for paragraph in document.paragraphs:
        txt = paragraph.text.strip()
        if txt == "Tham khảo tại:":
            in_references = True
            continue
        if not in_references:
            continue
        if not (txt in ref_set or txt.startswith(("http://", "https://"))):
            continue

        r_id = paragraph.part.relate_to(
            txt,
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
            is_external=True,
        )
        for run_el in list(paragraph._p.findall(qn("w:r"))):
            paragraph._p.remove(run_el)

        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(qn("r:id"), r_id)
        hyperlink.set(qn("w:history"), "1")

        run_el = OxmlElement("w:r")
        r_pr = OxmlElement("w:rPr")
        r_style = OxmlElement("w:rStyle")
        r_style.set(qn("w:val"), "Hyperlink")
        r_pr.append(r_style)
        color_el = OxmlElement("w:color")
        color_el.set(qn("w:val"), "0563C1")
        r_pr.append(color_el)
        underline = OxmlElement("w:u")
        underline.set(qn("w:val"), "single")
        r_pr.append(underline)
        run_el.append(r_pr)

        text_el = OxmlElement("w:t")
        text_el.text = txt
        run_el.append(text_el)
        hyperlink.append(run_el)
        paragraph._p.append(hyperlink)


def _format_malware_document(  # noqa: C901
    document: object,
    data: MalwareReportData,
    *,
    keep_package_header: bool = False,
) -> None:
    empty_ioc_headers: set[str] = set()
    if not keep_package_header:
        empty_ioc_headers.add("Package name:")
    if not data.md5_list:
        empty_ioc_headers.update({"MD5:", "Mã băm MD5:"})
    if not data.sha1_list:
        empty_ioc_headers.update({"SHA1:", "Mã băm SHA1:"})
    if not data.sha256_list:
        empty_ioc_headers.update({"SHA256:", "Mã băm SHA256:"})
    if not data.domains_list:
        empty_ioc_headers.update({"Domains:", "Tên miền:"})
    if not data.ips_list:
        empty_ioc_headers.update({"IPs:", "Địa chỉ IP:"})

    to_remove: list[object] = []
    for idx, paragraph in enumerate(document.paragraphs):
        txt = paragraph.text.strip()
        has_drawing = bool(paragraph._p.xpath(".//*[local-name()='drawing']"))
        if has_drawing:
            p_pr = paragraph._p.get_or_add_pPr()
            num_pr = p_pr.find(qn("w:numPr"))
            if num_pr is not None:
                p_pr.remove(num_pr)
            ind = p_pr.find(qn("w:ind"))
            if ind is None:
                ind = OxmlElement("w:ind")
                p_pr.append(ind)
            ind.set(qn("w:left"), "927")
            ind.attrib.pop(qn("w:hanging"), None)
            ind.attrib.pop(qn("w:firstLine"), None)
            _normalize_ppr_order(p_pr)
            _set_paragraph_justified(paragraph)
            continue

        if txt in empty_ioc_headers:
            to_remove.append(paragraph)
            continue

        # Remove empty recommendation or list paragraphs (except trailing signature space)
        if not txt and idx < len(document.paragraphs) - 1:
            p_pr = paragraph._p.pPr
            has_num = p_pr is not None and p_pr.find(qn("w:numPr")) is not None
            prev_txt = document.paragraphs[idx - 1].text.strip() if idx > 0 else ""
            if has_num or prev_txt == "Khuyến cáo thực hiện:":
                to_remove.append(paragraph)
                continue

        if txt.startswith("TT.ATTT đánh giá đây là nguy cơ mức "):
            sev_val = data.severity.value
            for r in paragraph.runs:
                r.text = ""
            parts = [
                ("\t", False, None),
                ("TT.ATTT", False, RGBColor(0x44, 0x72, 0xC4)),
                (" đánh giá đây là nguy cơ mức ", False, None),
                (sev_val, True, RGBColor(0xC0, 0x00, 0x00)),
                (".", False, None),
            ]
            for idx_part, (part_txt, is_bold, color_val) in enumerate(parts):
                run = paragraph.runs[idx_part] if idx_part < len(paragraph.runs) else paragraph.add_run()
                run.text = part_txt
                run.bold = is_bold
                run.font.name = "Times New Roman"
                run.font.size = Pt(13)
                if color_val is not None:
                    run.font.color.rgb = color_val
            _set_paragraph_justified(paragraph)
            continue

        if txt:
            _set_paragraph_justified(paragraph)

    for paragraph in to_remove:
        parent = paragraph._p.getparent()
        if parent is not None:
            parent.remove(paragraph._p)


def render_vulnerability_report(
    data: VulnerabilityReportData,
    template_path: Path,
    output_path: Path,
) -> Path:
    """Render a Vulnerability Alert report into a formatted DOCX file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = DocxTemplate(str(template_path))

    cve_dicts = []
    for cve in data.cve_list:
        cve_dicts.append(
            {
                "cve_id": cve.cve_id,
                "name": cve.name,
                "product": cve.product or data.products,
                "cvss": cve.cvss,
                "detail_paragraphs": cve.detail_paragraphs,
                "attack_scenarios": cve.attack_scenarios,
            }
        )

    context = canonicalize_security_terms({
        "report_id": data.report_id,
        "date_str": data.date_str,
        "title": data.title,
        "severity": data.severity.value,
        "products": data.products,
        "summary": data.summary,
        "qualifier_sentence": data.qualifier_sentence,
        "cve_list": cve_dicts,
        "conditions_list": data.conditions_list,
        "affected_versions": _version_groups(
            data.affected_versions, data.products, data.versions_list
        ),
        "fixed_versions": _version_groups(data.fixed_versions, data.products, []),
        "recommendations_list": data.recommendations_list,
        "reference_urls": data.reference_urls,
    })

    doc.render(context, autoescape=True)
    doc.save(str(output_path))
    rendered_document = Document(str(output_path))
    _format_cvss_lines(rendered_document, str(context.get("qualifier_sentence", "")))
    _convert_reference_urls_to_hyperlinks(rendered_document, list(context.get("reference_urls", [])))
    rendered_document.save(str(output_path))
    return output_path


def render_malware_report(
    data: MalwareReportData,
    template_path: Path,
    output_path: Path,
    image_assignments: dict[int, str] | None = None,
) -> Path:
    """Render a Malware Alert report into a formatted DOCX file with contextual images."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = DocxTemplate(str(template_path))

    assignments = image_assignments or data.image_assignments
    analysis_items: list[object] = []

    for idx, p in enumerate(data.analysis_paragraphs):
        p_clean = p.strip()
        if p_clean:
            analysis_items.append(p_clean)

        # Check if an image is assigned after this paragraph
        if idx in assignments:
            img_path = assignments[idx]
            if os.path.isfile(img_path):
                try:
                    norm_path = _normalize_image_for_docx(img_path)
                    analysis_items.append(InlineImage(doc, norm_path, width=Mm(142.5)))
                except Exception:
                    pass

    summary_clean = data.summary.strip()
    default_clean = data.default_malware_sentence.strip()
    if default_clean and "sau khi " not in summary_clean.lower() and default_clean not in summary_clean:
        full_summary = f"{summary_clean} {default_clean}".strip()
    else:
        full_summary = summary_clean

    android_hint_text = " ".join([data.name, data.summary, *data.analysis_paragraphs])
    pkg_list = list(dict.fromkeys(str(p).strip() for p in data.package_names_list if str(p).strip()))
    effective_is_android = (
        bool(data.is_android_malware)
        or bool(pkg_list)
        or is_android_malware_text(android_hint_text)
    )
    if effective_is_android and not pkg_list:
        pkg_list = [ANDROID_PACKAGE_FALLBACK]

    context = canonicalize_security_terms({
        "report_id": data.report_id,
        "date_str": data.date_str,
        "name": data.name,
        "summary": full_summary,
        "severity": data.severity.value,
        "region": data.region,
        "analysis_list": analysis_items,
        "package_names_list": pkg_list,
        "md5_list": data.md5_list,
        "sha1_list": data.sha1_list,
        "sha256_list": data.sha256_list,
        "domains_list": data.domains_list,
        "ips_list": data.ips_list,
        "recommendations": data.recommendations,
    })

    doc.render(context, autoescape=True)
    doc.save(str(output_path))
    rendered_document = Document(str(output_path))
    _format_malware_document(
        rendered_document,
        data,
        keep_package_header=bool(pkg_list),
    )
    rendered_document.save(str(output_path))
    return output_path
