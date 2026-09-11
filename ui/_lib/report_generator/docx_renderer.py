"""Docx rendering engine for vulnerability and malware alert reports."""

from __future__ import annotations

import os
import re
from pathlib import Path

from docx import Document
from docx.image.exceptions import UnrecognizedImageError
from docx.image.image import Image as DocxImage
from docx.shared import Mm, RGBColor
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


def sanitize_filename(filename: str) -> str:
    """Remove unsafe characters for Windows/Linux file systems."""
    return re.sub(r'[\\/*?:"<>|]', "_", filename).strip()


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


def _format_cvss_lines(document: object) -> None:
    for paragraph in document.paragraphs:
        if paragraph.text.startswith("Điểm CVSS:"):
            for run in paragraph.runs:
                run.bold = True
                run.font.color.rgb = RGBColor(0xFF, 0x00, 0x00)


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
    _format_cvss_lines(rendered_document)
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
                    analysis_items.append(InlineImage(doc, norm_path, width=Mm(150)))
                except Exception:
                    pass

    full_summary = f"{data.summary} {data.default_malware_sentence}".strip()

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
    return output_path
