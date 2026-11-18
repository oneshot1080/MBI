"""Renderer .docx cho báo cáo Cảnh báo nhanh về các lỗ hổng mới trên MongoDB.

Khuôn layout đo bằng `wordcraft-cli inspect` từ mẫu gốc
`[MTI-1303202601] Cảnh báo nhanh về các lỗ hổng mới.docx`:
- Khổ trang Landscape A4 (841.9pt x 595.3pt) kế thừa từ `quick_alert_template.docx`.
- Title bold 14pt màu vàng FFC000, giãn dòng 1.5, căn đều (justify).
- Heading "Tóm tắt cảnh báo" (Normal, bold, 1.5).
- Đoạn mở đầu style "Normal (Web)", thụt đầu dòng 36pt, giãn dòng 1.5:
  "TT.ATTT " xanh 4D94D9, "Cao" đậm đỏ FF0000, "Nghiêm trọng" đậm đỏ sẫm C00000.
- Heading "Bảng mô tả lỗ hổng" ("Normal (Web)", bold, 1.5).
- Bảng 5 cột `Mã CVE | Mức độ nghiêm trọng | Mô tả | Phiên bản bị ảnh hưởng | Đường dẫn tham khảo`
  style `Table Grid`, độ rộng `1980 | 1417 | 4651 | 2153 | 1479` twips, cột 4 là hyperlink "Tại đây".
- Dòng trống + Heading "Khuyến cáo thực hiện" (Normal, bold, 1.5) + List Paragraph numId=13
  (ilvl=0 cho câu dẫn và ilvl=1 cho từng nhánh bản vá).
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from ui._lib.report_generator.mongodb_patch import MongoDbPatchReportData

_COLOR_TITLE = RGBColor(0xFF, 0xC0, 0x00)
_COLOR_INTRO_TAG = RGBColor(0x4D, 0x94, 0xD9)
_COLOR_HIGH = RGBColor(0xFF, 0x00, 0x00)
_COLOR_CRITICAL = RGBColor(0xC0, 0x00, 0x00)

_LINE_1_5 = 1.5
_NUMID_RECOMMENDATION = 13

_TABLE_HEADER = (
    "Mã CVE",
    "Mức độ nghiêm trọng",
    "Mô tả",
    "Phiên bản bị ảnh hưởng",
    "Đường dẫn tham khảo",
)
_TABLE_COL_WIDTHS = (1980, 1417, 4651, 2153, 1479)
_TABLE_TOTAL_WIDTH = 13948


def _set_numbering(paragraph: object, num_id: int, ilvl: int = 0) -> None:
    """Gắn numPr (bullet) theo numbering.xml kế thừa từ template gốc."""
    p_pr = paragraph._p.get_or_add_pPr()
    num_pr = OxmlElement("w:numPr")
    ilvl_el = OxmlElement("w:ilvl")
    ilvl_el.set(qn("w:val"), str(ilvl))
    num_id_el = OxmlElement("w:numId")
    num_id_el.set(qn("w:val"), str(num_id))
    num_pr.append(ilvl_el)
    num_pr.append(num_id_el)
    p_pr.append(num_pr)


def _set_cell_width_and_valign(cell: object, width_dxa: int, *, center_valign: bool = False) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in list(tc_pr.findall(qn("w:tcW"))):
        tc_pr.remove(existing)
    tc_w = OxmlElement("w:tcW")
    tc_w.set(qn("w:w"), str(width_dxa))
    tc_w.set(qn("w:type"), "dxa")
    tc_pr.append(tc_w)

    if center_valign:
        for existing in list(tc_pr.findall(qn("w:vAlign"))):
            tc_pr.remove(existing)
        v_align = OxmlElement("w:vAlign")
        v_align.set(qn("w:val"), "center")
        tc_pr.append(v_align)


def _append_hyperlink(paragraph: object, text: str, url: str) -> object:
    """Gắn hyperlink 'Tại đây' với rStyle Hyperlink vào paragraph."""
    part = paragraph.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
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
    text_el.text = text
    run_el.append(text_el)
    hyperlink.append(run_el)
    paragraph._p.append(hyperlink)
    return hyperlink


def _normalize_ten_lo_hong(raw: str) -> str:
    cleaned = re.sub(r"^tên\s+lỗ\s+hổng\s*:\s*", "", raw.strip(), flags=re.IGNORECASE)
    if cleaned and not cleaned.endswith("."):
        cleaned += "."
    return f"Tên lỗ hổng: {cleaned}" if cleaned else "Tên lỗ hổng: Lỗ hổng bảo mật trên MongoDB Server."


def _merge_rows_with_draft(data: MongoDbPatchReportData, drafted: dict[str, Any] | None) -> tuple[str, list[dict[str, Any]]]:
    summary_impact = data.summary_impact
    draft_by_cve: dict[str, dict[str, Any]] = {}
    if isinstance(drafted, dict):
        if drafted.get("summary_impact"):
            summary_impact = str(drafted["summary_impact"]).strip().rstrip(".")
        for item in drafted.get("items") or []:
            if isinstance(item, dict) and item.get("cve_id"):
                draft_by_cve[str(item["cve_id"])] = item

    rows: list[dict[str, Any]] = []
    for base_row in data.table_rows:
        cve_id = str(base_row.get("cve_id") or "")
        d_item = draft_by_cve.get(cve_id, {})
        ten_lo_hong = str(d_item.get("ten_lo_hong") or base_row.get("ten_lo_hong") or "").strip()
        mo_ta = str(d_item.get("mo_ta") or base_row.get("mo_ta") or "").strip()
        rows.append(
            {
                "cve_id": cve_id,
                "severity_vi": str(base_row.get("severity_vi") or "Cao"),
                "ten_lo_hong": _normalize_ten_lo_hong(ten_lo_hong),
                "mo_ta": mo_ta,
                "affected_product": str(base_row.get("affected_product") or "MongoDB Server:"),
                "affected_ranges": list(base_row.get("affected_ranges") or []),
                "reference_url": str(
                    base_row.get("reference_url") or f"https://www.cve.org/CVERecord?id={cve_id}"
                ),
            }
        )
    return summary_impact, rows


def _disable_autospacing(paragraph: object) -> None:
    """Gắn beforeAutospacing=0 và afterAutospacing=0 cho style Normal (Web) giống mẫu gốc."""
    p_pr = paragraph._p.get_or_add_pPr()
    spacing = p_pr.find(qn("w:spacing"))
    if spacing is None:
        spacing = OxmlElement("w:spacing")
        p_pr.append(spacing)
    spacing.set(qn("w:before"), "0")
    spacing.set(qn("w:beforeAutospacing"), "0")
    spacing.set(qn("w:after"), "0")
    spacing.set(qn("w:afterAutospacing"), "0")


def _add_summary_paragraph(doc: Document, data: MongoDbPatchReportData, summary_impact: str) -> None:
    style_name = "Normal (Web)" if "Normal (Web)" in {s.name for s in doc.styles} else "Normal"
    p = doc.add_paragraph(style=style_name)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.line_spacing = _LINE_1_5
    p.paragraph_format.first_line_indent = Pt(36.0)
    p.paragraph_format.space_before = Pt(0.0)
    p.paragraph_format.space_after = Pt(0.0)
    _disable_autospacing(p)

    r_tag = p.add_run("TT.ATTT ")
    r_tag.font.color.rgb = _COLOR_INTRO_TAG

    if data.has_high and data.has_critical:
        p.add_run("cảnh báo nhanh các lỗ hổng mức từ ")
        r_cao = p.add_run("Cao")
        r_cao.bold = True
        r_cao.font.color.rgb = _COLOR_HIGH
        p.add_run(" đến ")
        r_nt = p.add_run("Nghiêm trọng")
        r_nt.bold = True
        r_nt.font.color.rgb = _COLOR_CRITICAL
    elif data.has_critical:
        p.add_run("cảnh báo nhanh các lỗ hổng mức ")
        r_nt = p.add_run("Nghiêm trọng")
        r_nt.bold = True
        r_nt.font.color.rgb = _COLOR_CRITICAL
    else:
        p.add_run("cảnh báo nhanh các lỗ hổng mức ")
        r_cao = p.add_run("Cao")
        r_cao.bold = True
        r_cao.font.color.rgb = _COLOR_HIGH

    p.add_run(
        f" trên MongoDB. Khai thác lỗ hổng thành công, tin tặc có thể {summary_impact} trên hệ thống nạn nhân."
    )


def _render_table(doc: Document, rows: list[dict[str, Any]]) -> None:
    table = doc.add_table(rows=len(rows) + 1, cols=5)
    if "Table Grid" in {s.name for s in doc.styles}:
        table.style = "Table Grid"

    tbl_pr = table._tbl.tblPr
    for existing in list(tbl_pr.findall(qn("w:tblW"))):
        tbl_pr.remove(existing)
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), str(_TABLE_TOTAL_WIDTH))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_pr.append(tbl_w)

    tbl_grid = table._tbl.tblGrid
    if tbl_grid is not None:
        for child in list(tbl_grid):
            tbl_grid.remove(child)
        for width_dxa in _TABLE_COL_WIDTHS:
            grid_col = OxmlElement("w:gridCol")
            grid_col.set(qn("w:w"), str(width_dxa))
            tbl_grid.append(grid_col)

    # Header row
    hdr_cells = table.rows[0].cells
    for col_idx, header_text in enumerate(_TABLE_HEADER):
        cell = hdr_cells[col_idx]
        _set_cell_width_and_valign(cell, _TABLE_COL_WIDTHS[col_idx], center_valign=True)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.line_spacing = _LINE_1_5
        run = p.add_run(header_text)
        run.bold = True

    # Data rows
    for row_offset, row_data in enumerate(rows, start=1):
        cells = table.rows[row_offset].cells

        # Col 0: Mã CVE
        _set_cell_width_and_valign(cells[0], _TABLE_COL_WIDTHS[0], center_valign=True)
        p0 = cells[0].paragraphs[0]
        p0.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p0.paragraph_format.line_spacing = _LINE_1_5
        r0 = p0.add_run(row_data["cve_id"])
        r0.bold = True

        # Col 1: Mức độ nghiêm trọng
        _set_cell_width_and_valign(cells[1], _TABLE_COL_WIDTHS[1], center_valign=True)
        p1 = cells[1].paragraphs[0]
        p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p1.paragraph_format.line_spacing = _LINE_1_5
        sev_text = row_data["severity_vi"]
        r1 = p1.add_run(sev_text)
        r1.bold = True
        r1.font.color.rgb = _COLOR_CRITICAL if sev_text == "Nghiêm trọng" else _COLOR_HIGH

        # Col 2: Mô tả (2 đoạn)
        _set_cell_width_and_valign(cells[2], _TABLE_COL_WIDTHS[2], center_valign=False)
        p2_first = cells[2].paragraphs[0]
        p2_first.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p2_first.paragraph_format.line_spacing = _LINE_1_5
        p2_first.add_run(row_data["ten_lo_hong"])

        p2_second = cells[2].add_paragraph(style="Normal")
        p2_second.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p2_second.paragraph_format.line_spacing = _LINE_1_5
        p2_second.add_run(row_data["mo_ta"])

        # Col 3: Phiên bản bị ảnh hưởng
        _set_cell_width_and_valign(cells[3], _TABLE_COL_WIDTHS[3], center_valign=False)
        p3_first = cells[3].paragraphs[0]
        p3_first.paragraph_format.line_spacing = _LINE_1_5
        p3_first.add_run(row_data["affected_product"])
        for ver_range in row_data["affected_ranges"]:
            p3_line = cells[3].add_paragraph(style="Normal")
            p3_line.paragraph_format.line_spacing = _LINE_1_5
            p3_line.add_run(str(ver_range))

        # Col 4: Đường dẫn tham khảo ("Tại đây")
        _set_cell_width_and_valign(cells[4], _TABLE_COL_WIDTHS[4], center_valign=True)
        p4 = cells[4].paragraphs[0]
        p4.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p4.paragraph_format.line_spacing = _LINE_1_5
        _append_hyperlink(p4, "Tại đây", row_data["reference_url"])


def render_mongodb_patch_report(
    data: MongoDbPatchReportData,
    drafted: dict[str, Any] | None,
    template_path: Path,
    out_path: Path,
) -> Path:
    """Dựng báo cáo Cảnh báo nhanh MongoDB từ quick_alert_template.docx."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(template_path, out_path)

    doc = Document(str(out_path))
    summary_impact, rows = _merge_rows_with_draft(data, drafted)
    normal_web_style = "Normal (Web)" if "Normal (Web)" in {s.name for s in doc.styles} else "Normal"

    # 1. Title
    p_title = doc.add_paragraph(style="Normal")
    p_title.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_title.paragraph_format.line_spacing = _LINE_1_5
    r_title = p_title.add_run(data.title)
    r_title.bold = True
    r_title.font.size = Pt(14.0)
    r_title.font.color.rgb = _COLOR_TITLE

    # 2. Tóm tắt cảnh báo
    p_sum_head = doc.add_paragraph(style="Normal")
    p_sum_head.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_sum_head.paragraph_format.line_spacing = _LINE_1_5
    r_sum_head = p_sum_head.add_run("Tóm tắt cảnh báo")
    r_sum_head.bold = True

    _add_summary_paragraph(doc, data, summary_impact)

    # 3. Bảng mô tả lỗ hổng
    p_tbl_head = doc.add_paragraph(style=normal_web_style)
    p_tbl_head.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_tbl_head.paragraph_format.line_spacing = _LINE_1_5
    p_tbl_head.paragraph_format.space_before = Pt(0.0)
    p_tbl_head.paragraph_format.space_after = Pt(0.0)
    _disable_autospacing(p_tbl_head)
    r_tbl_head = p_tbl_head.add_run("Bảng mô tả lỗ hổng")
    r_tbl_head.bold = True

    _render_table(doc, rows)

    # 4. Spacer + Khuyến cáo thực hiện
    p_spacer = doc.add_paragraph(style="Normal")
    p_spacer.paragraph_format.line_spacing = _LINE_1_5

    p_rec_head = doc.add_paragraph(style="Normal")
    p_rec_head.paragraph_format.line_spacing = _LINE_1_5
    r_rec_head = p_rec_head.add_run("Khuyến cáo thực hiện")
    r_rec_head.bold = True

    p_rec_lead = doc.add_paragraph(
        "Quản trị viên thực hiện cập nhật MongoDB Server lên phiên bản vá lỗi:",
        style="List Paragraph",
    )
    p_rec_lead.paragraph_format.line_spacing = _LINE_1_5
    _set_numbering(p_rec_lead, _NUMID_RECOMMENDATION, ilvl=0)

    for bullet in data.fixed_version_bullets:
        p_bullet = doc.add_paragraph(str(bullet), style="List Paragraph")
        p_bullet.paragraph_format.line_spacing = _LINE_1_5
        _set_numbering(p_bullet, _NUMID_RECOMMENDATION, ilvl=1)

    doc.save(str(out_path))
    return out_path
