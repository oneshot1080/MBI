"""Docx rendering engine for vulnerability and malware alert reports."""

from __future__ import annotations

import os
import re
from pathlib import Path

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
from ui._lib.report_generator.sentence_builder import canonicalize_security_terms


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


def _set_paragraph_justified(paragraph: object) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    jc = p_pr.find(qn("w:jc"))
    if jc is None:
        jc = OxmlElement("w:jc")
        p_pr.append(jc)
    jc.set(qn("w:val"), "both")


def _format_cvss_lines(document: object, qualifier_sentence: str = "") -> None:
    qual_clean = qualifier_sentence.strip()
    for paragraph in document.paragraphs:
        txt = paragraph.text.strip()
        if txt:
            _set_paragraph_justified(paragraph)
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
            for run in paragraph.runs:
                run.bold = False
                run.font.color.rgb = RGBColor(0xEE, 0x00, 0x00)


def _format_malware_document(document: object, data: MalwareReportData) -> None:  # noqa: C901
    empty_ioc_headers: set[str] = set()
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

    context = canonicalize_security_terms({
        "report_id": data.report_id,
        "date_str": data.date_str,
        "name": data.name,
        "summary": full_summary,
        "severity": data.severity.value,
        "region": data.region,
        "analysis_list": analysis_items,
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
    _format_malware_document(rendered_document, data)
    rendered_document.save(str(output_path))
    return output_path
