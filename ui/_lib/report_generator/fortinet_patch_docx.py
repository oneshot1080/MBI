"""Renderer .docx cho báo cáo lỗ hổng Fortinet PSIRT patch day.

Tái dùng khuôn layout của báo cáo Patch Tuesday Microsoft (template +
numbering + helpers trong ``patch_tuesday_docx``) với phần dẫn nhập, câu
cảnh báo và bảng tổng hợp riêng của Fortinet:

- Title bold 14pt màu vàng; câu dẫn nhập: "TT.ATTT" xanh Office,
  "Fortinet PSIRT" đậm, tổng số advisory đậm đỏ FF0000.
- Breakdown theo mức severity (Critical/High/...) dòng 1.15 + space 8pt.
- Câu cảnh báo MỘT câu gộp các CVE mức Critical (deep-dive), chỉ CVE đỏ đậm.
- Deep-dive: y hệt khuôn phân tích MSRC (numId, indent đã khớp bản gốc).
- Bảng cuối 6 cột `CVE ID | FG-IR | Sản phẩm | Loại lỗ hổng | CVSS | Điều kiện`,
  viền navy từng ô, CVE là hyperlink tới advisory FortiGuard; cell "Critical"
  đậm đỏ EE0000 như bảng gốc.
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from ui._lib.report_generator.fortinet_patch import FortinetPatchReportData, PSIRT_BASE
from ui._lib.report_generator.patch_tuesday_docx import (
    _add_paragraph,
    _add_runs_paragraph,
    _alert_paragraph,
    _append_hyperlink,
    _COLOR_ALERT,
    _COLOR_INTRO_TAG,
    _COLOR_STATUS,
    _COLOR_TITLE,
    _LINE_TIGHT,
    _NUMID_BREAKDOWN,
    _render_deep_dive,
    _style_table_cell,
)

_TABLE_HEADER = ("CVE ID", "FG-IR", "Sản phẩm", "Loại lỗ hổng", "CVSS", "Điều kiện")
_TABLE_COL_WIDTHS = (2050, 1250, 1900, 2500, 650, 660)  # twips


def _summary_intro_parts(data: FortinetPatchReportData) -> list[dict]:
    """Câu dẫn nhập: TT.ATTT xanh, Fortinet PSIRT đậm, tổng số advisory đỏ đậm."""
    return [
        {"text": "TT.ATTT", "color": _COLOR_INTRO_TAG},
        {"text": " thông tin về các lỗ hổng bảo mật của hãng "},
        {"text": "Fortinet", "bold": True},
        {"text": " công bố trong đợt PSIRT ngày " + data.publish_label + ", "},
        {"text": str(data.total_count), "bold": True, "color": _COLOR_ALERT},
        {"text": " advisory được liệt kê trong danh sách này. "},
        {"text": "Số lượng advisory theo mức độ nghiêm trọng như sau:", "bold": True},
    ]


def _alert_sentences(data: FortinetPatchReportData) -> list[tuple[str, list[str]]]:
    """MỘT câu duy nhất cho toàn bộ CVE mức Critical của đợt công bố."""
    criticals = [str(ev.cve_id) for ev in data.deep_dive_evidence]
    if not criticals:
        return []
    return [
        (
            f"Có {len(criticals):02d} lỗ hổng được đánh giá mức Critical (CVSS từ 9.0 trở lên) là: ",
            criticals,
        )
    ]


def _render_table(doc: Document, data: FortinetPatchReportData) -> None:
    rows = len(data.table_rows) + 1
    table = doc.add_table(rows=rows, cols=6)

    tbl_pr = table._tbl.tblPr
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), "5000")
    tbl_w.set(qn("w:type"), "pct")
    tbl_pr.append(tbl_w)
    cell_mar = OxmlElement("w:tblCellMar")
    for edge in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:w"), "15")
        el.set(qn("w:type"), "dxa")
        cell_mar.append(el)
    tbl_pr.append(cell_mar)

    header = table.rows[0]
    for index, value in enumerate(_TABLE_HEADER):
        header.cells[index].text = value
        _style_table_cell(header.cells[index], bold=True, width_twips=_TABLE_COL_WIDTHS[index])
    for offset, row in enumerate(data.table_rows, start=1):
        for index, value in enumerate(row):
            cell = table.rows[offset].cells[index]
            cell.text = str(value)
            if index == 0 and str(value).startswith("CVE-"):
                # cột CVE ID: hyperlink tới advisory FortiGuard
                fgir = str(row[1])
                para = cell.paragraphs[0]
                for run in list(para.runs):
                    run._r.getparent().remove(run._r)
                _append_hyperlink(para, str(value), f"{PSIRT_BASE}/{fgir}", use_hyperlink_style=True)
            _style_table_cell(cell, bold=False, width_twips=_TABLE_COL_WIDTHS[index], text=str(value))


def render_fortinet_patch_report(
    data: FortinetPatchReportData,
    deep_dives: list[dict],
    template_path: Path,
    out_path: Path,
) -> Path:
    """Dựng báo cáo Fortinet PSIRT từ template Patch Tuesday, trả về file kết quả."""
    import shutil

    out_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(template_path, out_path)

    doc = Document(str(out_path))

    _add_paragraph(doc, data.title, bold=True, color=_COLOR_TITLE, size_pt=14.0)
    _add_paragraph(doc, "Tóm tắt cảnh báo", bold=True)
    _add_runs_paragraph(doc, _summary_intro_parts(data))
    for label, count in data.severity_counts:
        if count:
            _add_paragraph(
                doc,
                f"{count} advisory mức {label}",
                line=_LINE_TIGHT,
                num_id=_NUMID_BREAKDOWN,
                space_after_pt=8.0,
            )
    for prefix, cves in _alert_sentences(data):
        _alert_paragraph(doc, prefix, cves)

    _add_paragraph(doc, "Mô tả về lỗ hổng", bold=True, justify=False)
    for dive in deep_dives:
        # phien_ban dạng "Sản phẩm Nhánh: lo – hi" -> nhóm lồng sản phẩm/nhánh
        _render_deep_dive(doc, dive, exploited=data.exploited, grouped=True)

    _add_paragraph(
        doc,
        f"Danh sách tổng hợp {data.total_count} advisory của Fortinet "
        f"được công bố trong đợt PSIRT ngày {data.publish_label}:",
        bold=True,
        color=_COLOR_STATUS,
    )
    _render_table(doc, data)

    doc.save(str(out_path))
    return out_path
