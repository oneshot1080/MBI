"""Renderer .docx cho báo cáo Patch Tuesday Microsoft.

Khuôn layout đo bằng `wordcraft-cli inspect` từ báo cáo gốc:
- Chuẩn layout 04/2026: title bold 14pt màu vàng BF9000, câu dẫn nhập xanh
  Office 4472C4, dòng cảnh báo và điểm CVSSv3 đỏ FF0000, link MSRC văn bản
  thường, dòng đỏ "Danh sách tổng hợp ..." dẫn vào bảng cuối.
- Khối tóm tắt và các heading bằng style `Normal`; khối mô tả lỗ hổng bằng
  style `List Paragraph` (definition kế thừa từ template gốc 04/2026).
- Bảng 4 cột `Tag | CVE ID | CVE Title | Severity` cuối tài liệu.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from ui._lib.report_generator.patch_tuesday import PatchTuesdayReportData

_COLOR_TITLE = RGBColor(0xBF, 0x90, 0x00)
_COLOR_SUMMARY_INTRO = RGBColor(0x44, 0x72, 0xC4)
_COLOR_ALERT = RGBColor(0xFF, 0x00, 0x00)
_COLOR_CVSS = RGBColor(0xFF, 0x00, 0x00)

_TABLE_HEADER = ("Tag", "CVE ID", "CVE Title", "Severity")


_LINE_1_5 = 1.5
_LINE_TIGHT = 1.15  # breakdown và câu cảnh báo của bản gốc dùng 1.15 (multiple)

# numId trong numbering.xml của template gốc: mỗi vai trò một kiểu bullet
_NUMID_BREAKDOWN = 1   # bullet ô vuông Wingdings
_NUMID_CVE_HEADER = 2  # bullet gạch ngang
_NUMID_CVSS = 3        # bullet tròn
_NUMID_ITEMS = 4       # điều kiện + phiên bản items
_NUMID_LINK = 5
_NUMID_KHUYEN_CAO = 6


def _set_numbering(paragraph: object, num_id: int, ilvl: int = 0) -> None:
    """Gắn numPr (bullet) theo numbering.xml kế thừa từ template gốc."""
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    p_pr = paragraph._p.get_or_add_pPr()
    num_pr = OxmlElement("w:numPr")
    ilvl_el = OxmlElement("w:ilvl")
    ilvl_el.set(qn("w:val"), str(ilvl))
    num_id_el = OxmlElement("w:numId")
    num_id_el.set(qn("w:val"), str(num_id))
    num_pr.append(ilvl_el)
    num_pr.append(num_id_el)
    p_pr.append(num_pr)


def _add_paragraph(
    doc: Document,
    text: str,
    *,
    style: str = "Normal",
    bold: bool = False,
    color: RGBColor | None = None,
    size_pt: float | None = None,
    line: float = _LINE_1_5,
    justify: bool = True,
    num_id: int | None = None,
) -> object:
    paragraph = doc.add_paragraph(text, style=style)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if justify else None
    paragraph.paragraph_format.line_spacing = line
    for run in paragraph.runs:
        run.bold = bold or None
        if color is not None:
            run.font.color.rgb = color
        if size_pt is not None:
            run.font.size = Pt(size_pt)
    if num_id is not None:
        _set_numbering(paragraph, num_id)
    return paragraph


def _summary_intro(data: PatchTuesdayReportData) -> str:
    # bản gốc dùng NBSP ngay sau con số và kết câu bằng dẫn nhập danh sách nhóm
    return (
        "TT.ATTT thông tin về các bản vá lỗi – Patch Tuesday từ hãng Microsoft "
        f"công bố tháng {data.month_label}, {data.total_count}\u00a0lỗ hổng của Microsoft "
        "được liệt kê trong danh sách này. Số lượng lỗ hổng của các nhóm như sau: "
    )


def _alert_sentences(data: PatchTuesdayReportData) -> list[str]:
    """Số lượng "05." — báo cáo gốc đếm đủ hai chữ số (01, 02, ...)."""
    sentences = []
    if data.disclosed:
        sentences.append(
            f"Có {len(data.disclosed):02d} lỗ hổng được tiết lộ công khai bao gồm: "
            + ", ".join(data.disclosed) + "."
        )
    if data.exploited:
        # khuôn câu của bản gốc 04/2026
        sentences.append(
            f"Có {len(data.exploited):02d} lỗ hổng được công bố đang được khai thác tích cực "
            "ngoài thực tế là: " + ", ".join(data.exploited) + "."
        )
    return sentences


def _render_deep_dive(doc: Document, dive: dict, exploited: list[str]) -> None:
    cve_id = str(dive.get("cve_id") or "")
    khai_thac = str(dive.get("khai_thac_thanh_cong") or "").strip()
    if khai_thac and not khai_thac.lower().startswith("khai thác"):
        khai_thac = f"Khai thác lỗ hổng thành công: {khai_thac}"
    if not khai_thac:
        khai_thac = "Khai thác lỗ hổng thành công: cần cập nhật hậu quả kỹ thuật."

    _add_paragraph(doc, f"{cve_id}: {dive.get('title_vi', '')}", style="List Paragraph", bold=True, num_id=_NUMID_CVE_HEADER)
    _add_paragraph(doc, "Phân tích lỗ hổng:", style="List Paragraph", bold=True)
    _add_paragraph(doc, f"Điểm CVSSv3: {dive.get('cvss') or 'chưa rõ'}", style="List Paragraph", bold=True, color=_COLOR_CVSS, num_id=_NUMID_CVSS)
    _add_paragraph(doc, khai_thac, style="List Paragraph")
    if str(dive.get("cve_id")) in exploited:
        _add_paragraph(
            doc,
            "Lỗ hổng đã được khai thác tích cực ngoài thực tế.",
            style="List Paragraph",
            color=_COLOR_CVSS,
        )
    for paragraph in dive.get("nguyen_nhan", []):
        _add_paragraph(doc, str(paragraph), style="List Paragraph")
    _add_paragraph(doc, "Điều kiện khai thác:", style="List Paragraph", num_id=_NUMID_CVSS)
    for condition in dive.get("dieu_kien", []):
        _add_paragraph(doc, str(condition), style="List Paragraph", num_id=_NUMID_ITEMS)

    _add_paragraph(doc, "Phiên bản bị ảnh hưởng", bold=True)
    for version in dive.get("phien_ban", []):
        _add_paragraph(doc, str(version), style="List Paragraph", num_id=_NUMID_ITEMS)

    _add_paragraph(doc, "Khuyến cáo thực hiện:", bold=True)
    _add_paragraph(doc, str(dive.get("khuyen_cao", "")), style="List Paragraph", num_id=_NUMID_KHUYEN_CAO)

    _add_paragraph(doc, "Thông tin tham khảo:", bold=True)
    link = str(dive.get("link") or f"https://msrc.microsoft.com/update-guide/vulnerability/{cve_id}")
    _add_paragraph(doc, link, style="List Paragraph", num_id=_NUMID_LINK)
    _add_paragraph(doc, "", style="Normal")


def _render_table(doc: Document, data: PatchTuesdayReportData) -> None:
    rows = len(data.table_rows) + 1
    table = doc.add_table(rows=rows, cols=4)
    for index, value in enumerate(_TABLE_HEADER):
        table.rows[0].cells[index].text = value
    for offset, row in enumerate(data.table_rows, start=1):
        for index, value in enumerate(row):
            table.rows[offset].cells[index].text = str(value)


def render_patch_tuesday_report(
    data: PatchTuesdayReportData,
    deep_dives: list[dict],
    template_path: Path,
    out_path: Path,
) -> Path:
    """Dựng báo cáo Patch Tuesday từ template, trả về đường dẫn file kết quả."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(template_path, out_path)

    doc = Document(str(out_path))

    _add_paragraph(doc, data.title, bold=True, color=_COLOR_TITLE, size_pt=14.0)
    _add_paragraph(doc, "Tóm tắt cảnh báo", bold=True)
    _add_paragraph(doc, _summary_intro(data), color=_COLOR_SUMMARY_INTRO, line=_LINE_TIGHT)
    for label, count in data.breakdown:
        if count:
            _add_paragraph(doc, f"{count} lỗ hổng {label}", line=_LINE_TIGHT, num_id=_NUMID_BREAKDOWN)
    for sentence in _alert_sentences(data):
        _add_paragraph(doc, sentence, color=_COLOR_ALERT, bold=True, line=_LINE_TIGHT)

    _add_paragraph(doc, "Mô tả về lỗ hổng", bold=True, justify=False)
    for dive in deep_dives:
        _render_deep_dive(doc, dive, exploited=data.exploited)

    _add_paragraph(
        doc,
        f"Danh sách tổng hợp {data.total_count} lỗ hổng của Microsoft và các lỗ hổng "
        f"của bên thứ ba được công bố trong Patch Tuesday tháng {data.month_label}:",
        bold=True,
        color=_COLOR_ALERT,
    )
    _render_table(doc, data)

    doc.save(str(out_path))
    return out_path
