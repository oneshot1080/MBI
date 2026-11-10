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


def _add_paragraph(
    doc: Document,
    text: str,
    *,
    style: str = "Normal",
    bold: bool = False,
    color: RGBColor | None = None,
    size_pt: float | None = None,
) -> object:
    paragraph = doc.add_paragraph(text, style=style)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    for run in paragraph.runs:
        run.bold = bold or None
        if color is not None:
            run.font.color.rgb = color
        if size_pt is not None:
            run.font.size = Pt(size_pt)
    return paragraph


def _summary_intro(data: PatchTuesdayReportData) -> str:
    return (
        "TT.ATTT thông tin về các bản vá lỗi – Patch Tuesday từ hãng Microsoft "
        f"công bố tháng {data.month_label}, {data.total_count} lỗ hổng của Microsoft "
        "được liệt kê trong danh sách các bản vá đợt này."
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


def _render_deep_dive(doc: Document, dive: dict) -> None:
    cve_id = str(dive.get("cve_id") or "")
    khai_thac = str(dive.get("khai_thac_thanh_cong") or "").strip()
    if khai_thac and not khai_thac.lower().startswith("khai thác"):
        khai_thac = f"Khai thác lỗ hổng thành công: {khai_thac}"
    if not khai_thac:
        khai_thac = "Khai thác lỗ hổng thành công: cần cập nhật hậu quả kỹ thuật."

    _add_paragraph(doc, f"{cve_id}: {dive.get('title_vi', '')}", style="List Paragraph", bold=True)
    _add_paragraph(doc, "Phân tích lỗ hổng:", style="List Paragraph", bold=True)
    _add_paragraph(doc, f"Điểm CVSSv3: {dive.get('cvss') or 'chưa rõ'}", style="List Paragraph", bold=True, color=_COLOR_CVSS)
    _add_paragraph(doc, khai_thac, style="List Paragraph")
    for paragraph in dive.get("nguyen_nhan", []):
        _add_paragraph(doc, str(paragraph), style="List Paragraph")
    _add_paragraph(doc, "Điều kiện khai thác:", style="List Paragraph")
    for condition in dive.get("dieu_kien", []):
        _add_paragraph(doc, str(condition), style="List Paragraph")

    _add_paragraph(doc, "Phiên bản bị ảnh hưởng", bold=True)
    for version in dive.get("phien_ban", []):
        _add_paragraph(doc, str(version), style="List Paragraph")

    _add_paragraph(doc, "Khuyến cáo thực hiện:", bold=True)
    _add_paragraph(doc, str(dive.get("khuyen_cao", "")), style="List Paragraph")

    _add_paragraph(doc, "Thông tin tham khảo:", bold=True)
    link = str(dive.get("link") or f"https://msrc.microsoft.com/update-guide/vulnerability/{cve_id}")
    _add_paragraph(doc, link, style="List Paragraph")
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
    _add_paragraph(doc, _summary_intro(data), color=_COLOR_SUMMARY_INTRO)
    for label, count in data.breakdown:
        if count:
            _add_paragraph(doc, f"{count} lỗ hổng {label}")
    for sentence in _alert_sentences(data):
        _add_paragraph(doc, sentence, color=_COLOR_ALERT, bold=True)

    _add_paragraph(doc, "Mô tả về lỗ hổng", bold=True)
    for dive in deep_dives:
        _render_deep_dive(doc, dive)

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
