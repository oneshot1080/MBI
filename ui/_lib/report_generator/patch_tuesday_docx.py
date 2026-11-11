"""Renderer .docx cho báo cáo Patch Tuesday Microsoft.

Khuôn layout đo bằng `wordcraft-cli inspect` từ báo cáo gốc 04/2026:
- Title bold 14pt màu vàng BF9000; câu dẫn nhập: chỉ chữ "TT.ATTT" xanh
  Office 4472C4, cụm "Patch Tuesday" đậm, tổng số lỗ hổng đậm màu đỏ FF0000,
  dòng 1.5.
- Block tóm tắt (breakdown + câu cảnh báo) dòng 1.15; câu cảnh báo chỉ bôi đỏ
  mã CVE (phần chữ đen).
- Deep-dive: bullet theo numbering kế thừa từ template (numId: 2 tên CVE,
  3 CVSS/điều-kiện, 4 khai-thác + mục, 6 khuyến cáo, 5 link).
- Link MSRC là hyperlink thật (ngoại tuyến + gạch chân).
- Bảng 4 cột `Tag | CVE ID | CVE Title | Severity` cuối tài liệu, dẫn đầu bằng
  dòng đỏ "Danh sách tổng hợp ...".
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Twips

from ui._lib.report_generator.patch_tuesday import PatchTuesdayReportData

_COLOR_TITLE = RGBColor(0xBF, 0x90, 0x00)
_COLOR_INTRO_TAG = RGBColor(0x44, 0x72, 0xC4)
_COLOR_ALERT = RGBColor(0xFF, 0x00, 0x00)
_COLOR_STATUS = RGBColor(0xEE, 0x00, 0x00)
_COLOR_HYPERLINK = RGBColor(0x05, 0x63, 0xC1)

_LINE_1_5 = 1.5
_LINE_TIGHT = 1.15

# numId trong numbering.xml của template gốc: mỗi vai trò một độ thụt riêng
# (numId -> left indent: 927, 720, 1440, 1440, 1083, 2160)
_NUMID_BREAKDOWN = 1    # 927
_NUMID_CVE_HEADER = 2   # 720
_NUMID_CVSS = 3         # 1440 -- CVSS, câu khai thác + nguyên nhân, label điều kiện
_NUMID_PHIEN_BAN = 4    # 1440 -- mục phiên bản bị ảnh hưởng
_NUMID_KHUYEN_CAO = 5   # 1083 -- thân khuyến cáo + link MSRC
_NUMID_DIEU_KIEN = 15   # 1800 -- mục điều kiện khai thác (biến thể đa số bản gốc
                         # numId=6 left=1843 là biến thể thiểu số, chỉ 2.2pt khác)

# Bản gốc 04/2026 ghi đè trực tiếp ind left=1418 trên thân khuyến cáo và
# left=1418 + hanging=425 trên dòng link (kể cả link trong bảng dùng numId khác);
# nếu bỏ qua, hai dòng này rơi về 1083 twips của numbering def và lệch trái 16.7pt.
_INDENT_KHUYEN_CAO = 1418

_TABLE_HEADER = ("Tag", "CVE ID", "CVE Title", "Severity")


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
    space_after_pt: float | None = None,
    left_twips: int | None = None,
    hanging_twips: int | None = None,
) -> object:
    paragraph = doc.add_paragraph(text, style=style)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if justify else None
    paragraph.paragraph_format.line_spacing = line
    if space_after_pt is not None:
        paragraph.paragraph_format.space_after = Pt(space_after_pt)
    if left_twips is not None:
        paragraph.paragraph_format.left_indent = Twips(left_twips)
    if hanging_twips is not None:
        paragraph.paragraph_format.first_line_indent = -Twips(hanging_twips)
    for run in paragraph.runs:
        run.bold = bold or None
        if color is not None:
            run.font.color.rgb = color
        if size_pt is not None:
            run.font.size = Pt(size_pt)
    if num_id is not None:
        _set_numbering(paragraph, num_id)
    return paragraph


def _add_runs_paragraph(
    doc: Document,
    parts: list[dict],
    *,
    style: str = "Normal",
    line: float = _LINE_1_5,
    justify: bool = True,
    num_id: int | None = None,
) -> object:
    """Paragraph dựng từ nhiều run: mỗi part = {"text", "bold"?, "color"?}."""
    paragraph = doc.add_paragraph(style=style)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if justify else None
    paragraph.paragraph_format.line_spacing = line
    for part in parts:
        run = paragraph.add_run(part["text"])
        run.bold = part.get("bold") or None
        color = part.get("color")
        if color is not None:
            run.font.color.rgb = color
    if num_id is not None:
        _set_numbering(paragraph, num_id)
    return paragraph


def _append_hyperlink(
    paragraph: object,
    text: str,
    url: str,
    *,
    color: str = "0563C1",
    bold: bool = False,
    use_hyperlink_style: bool = False,
) -> object:
    """Gắn một hyperlink (external rel + underline) vào cuối paragraph."""
    part = paragraph.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    if use_hyperlink_style:
        hyperlink.set(qn("w:tgtFrame"), "_blank")
        hyperlink.set(qn("w:history"), "1")

    run_el = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")
    if use_hyperlink_style:
        r_style = OxmlElement("w:rStyle")
        r_style.set(qn("w:val"), "Hyperlink")
        r_pr.append(r_style)
    if bold:
        r_pr.append(OxmlElement("w:b"))
    color_el = OxmlElement("w:color")
    color_el.set(qn("w:val"), color)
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


def _msrc_url(cve_id: str) -> str:
    return f"https://msrc.microsoft.com/update-guide/vulnerability/{cve_id}"


def _add_hyperlink(doc: Document, url: str, *, line: float = _LINE_1_5, num_id: int | None = None,
                   left_twips: int | None = None, hanging_twips: int | None = None) -> object:
    """Link MSRC là hyperlink thật: quan hệ external + run gạch chân."""
    paragraph = doc.add_paragraph(style="List Paragraph")
    paragraph.paragraph_format.line_spacing = line
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if left_twips is not None:
        paragraph.paragraph_format.left_indent = Twips(left_twips)
    if hanging_twips is not None:
        paragraph.paragraph_format.first_line_indent = -Twips(hanging_twips)
    _append_hyperlink(paragraph, url, url)
    if num_id is not None:
        _set_numbering(paragraph, num_id)
    return paragraph


def _summary_intro_parts(data: PatchTuesdayReportData) -> list[dict]:
    """Câu dẫn nhập như bản gốc: TT.ATTT xanh, Patch Tuesday đậm, số tổng đỏ đậm."""
    return [
        {"text": "TT.ATTT", "color": _COLOR_INTRO_TAG},
        {"text": " thông tin về các bản vá lỗi – "},
        {"text": "Patch Tuesday", "bold": True},
        {"text": " từ hãng Microsoft công bố tháng " + data.month_label + ", "},
        {"text": str(data.total_count), "bold": True, "color": _COLOR_ALERT},
        {"text": "\u00a0lỗ hổng của Microsoft được liệt kê trong danh sách này. "},
        {"text": "Số lượng lỗ hổng của các nhóm như sau: ", "bold": True},
    ]


def _alert_paragraph(doc: Document, prefix: str, cves: list[str]) -> object:
    """Câu cảnh báo: chữ đen, mã CVE là hyperlink đỏ đậm tới MSRC."""
    paragraph = doc.add_paragraph(style="Normal")
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    paragraph.paragraph_format.line_spacing = _LINE_TIGHT
    paragraph.paragraph_format.left_indent = Pt(567 / 20)  # w:ind left=567 twips của bản gốc
    paragraph.add_run(prefix)
    for index, cve in enumerate(cves):
        cve_run = paragraph.add_run(cve)
        cve_run.bold = True
        cve_run.font.color.rgb = _COLOR_ALERT
        if index < len(cves) - 1:
            paragraph.add_run(", ")
    paragraph.add_run(".")
    return paragraph


def _alert_sentences(data: PatchTuesdayReportData) -> list[tuple[str, list[str]]]:
    """Khuôn gốc 04/2026: MỘT câu duy nhất cho toàn bộ zero-day của chu kỳ."""
    zero_days = sorted(set(data.disclosed) | set(data.exploited))
    if not zero_days:
        return []
    return [
        (
            f"Có {len(zero_days):02d} lỗ hổng được công bố đang được khai thác tích cực ngoài thực tế là: ",
            zero_days,
        )
    ]


_PHIEN_BAN_LINE_RE = re.compile(r"^(?P<product>.+?)\s+(?P<branch>\d[\w.]*)\s*:\s*(?P<value>.+)$")
_PHIEN_BAN_RANGE_RE = re.compile(r"^(?P<lo>[\w.]+)\s*[–-]\s*(?P<hi>[\w.]+)$")
_PHIEN_BAN_BRANCH_INDENT = 1800  # twips, thụt 1 cấp so với dòng sản phẩm (1440)


def _render_grouped_phien_ban(doc: Document, lines: list[str]) -> bool:
    """Phân tích dòng 'Sản phẩm Nhánh: giá trị' thành nhóm lồng:

    - 1 bullet/sản phẩm (numId PHIEN_BAN 1440)
    - mỗi nhánh một dòng giá trị thụt sâu hơn (1800 twips, không bullet);
      giá trị dạng 'lo – hi' viết lại thành 'lo đến hi'.

    Trả về False nếu có dòng không khớp cấu trúc để caller render phẳng như cũ.
    """
    parsed: list[tuple[str, str, str]] = []
    for line in lines:
        m = _PHIEN_BAN_LINE_RE.match(line.strip())
        if not m:
            return False
        parsed.append((m.group("product"), m.group("branch"), m.group("value").strip()))
    if not parsed:
        return False

    from collections import OrderedDict
    # dict(product -> [value]) giữ thứ tự xuất hiện
    groups: OrderedDict[str, list[tuple[str, str]]] = OrderedDict()
    for product, branch, value in parsed:
        groups.setdefault(product, []).append((branch, value))

    for product, rows in groups.items():
        _add_paragraph(doc, product, style="List Paragraph", num_id=_NUMID_PHIEN_BAN)
        for branch, value in rows:
            if value == f"{branch} mọi phiên bản":
                text = f"mọi phiên bản thuộc nhánh {branch}"
            else:
                r = _PHIEN_BAN_RANGE_RE.match(value)
                text = f"{r.group('lo')} đến {r.group('hi')}" if r else value
            _add_paragraph(doc, f"■ {text}", style="List Paragraph", left_twips=_PHIEN_BAN_BRANCH_INDENT)
    return True


def _render_deep_dive(doc: Document, dive: dict, exploited: list[str], *, grouped: bool = False) -> None:
    cve_id = str(dive.get("cve_id") or "")
    khai_thac = str(dive.get("khai_thac_thanh_cong") or "").strip()
    m = re.match(r"^(khai thác lỗ hổng thành công)\s*[,，:]\s*(.+)$", khai_thac, re.IGNORECASE)
    if m:
        rest = m.group(2)
        khai_thac = f"Khai thác lỗ hổng thành công: {rest[0].upper()}{rest[1:]}"
    elif khai_thac and not khai_thac.lower().startswith("khai thác"):
        khai_thac = f"Khai thác lỗ hổng thành công: {khai_thac}"
    if not khai_thac:
        khai_thac = "Khai thác lỗ hổng thành công: cần cập nhật hậu quả kỹ thuật."

    _add_paragraph(
        doc, f"{cve_id}: {dive.get('title_vi', '')}", style="List Paragraph", bold=True, num_id=_NUMID_CVE_HEADER
    )
    _add_paragraph(doc, "Phân tích lỗ hổng:", style="List Paragraph", bold=True)
    _add_paragraph(doc, f"Điểm CVSSv3: {dive.get('cvss') or 'chưa rõ'}", style="List Paragraph", bold=True, color=_COLOR_ALERT, num_id=_NUMID_CVSS)
    _add_paragraph(doc, khai_thac, style="List Paragraph", num_id=_NUMID_CVSS)
    if cve_id in exploited:
        _add_paragraph(
            doc,
            "Lỗ hổng đã được khai thác tích cực ngoài thực tế.",
            style="List Paragraph",
            color=_COLOR_STATUS,
        )
    for paragraph in dive.get("nguyen_nhan", []):
        _add_paragraph(doc, str(paragraph), style="List Paragraph", num_id=_NUMID_CVSS)
    _add_paragraph(doc, "Điều kiện khai thác:", style="List Paragraph", bold=True, num_id=_NUMID_CVSS)
    for condition in dive.get("dieu_kien", []):
        _add_paragraph(doc, str(condition), style="List Paragraph", num_id=_NUMID_DIEU_KIEN)

    _add_paragraph(doc, "Phiên bản bị ảnh hưởng", style="List Paragraph", bold=True)
    phien_ban = [str(v) for v in dive.get("phien_ban", [])]
    if grouped and _render_grouped_phien_ban(doc, phien_ban):
        pass  # đã dựng xong dạng sản phẩm -> nhánh
    else:
        for version in phien_ban:
            _add_paragraph(doc, version, style="List Paragraph", num_id=_NUMID_PHIEN_BAN)

    _add_paragraph(doc, "Khuyến cáo thực hiện:", style="List Paragraph", bold=True)
    _add_paragraph(doc, str(dive.get("khuyen_cao", "")), style="List Paragraph",
                   num_id=_NUMID_KHUYEN_CAO, left_twips=_INDENT_KHUYEN_CAO)

    _add_paragraph(doc, "Thông tin tham khảo:", style="List Paragraph", bold=True)
    link = str(dive.get("link") or f"https://msrc.microsoft.com/update-guide/vulnerability/{cve_id}")
    _add_hyperlink(doc, link, num_id=_NUMID_KHUYEN_CAO, left_twips=_INDENT_KHUYEN_CAO, hanging_twips=425)
    _add_paragraph(doc, "", style="Normal")


_TABLE_COL_WIDTHS = (2865, 856, 4149, 1140)  # twips, theo tblGrid bản gốc
_TABLE_BORDER = "1D3652"  # viền navy của bảng gốc


def _style_table_cell(cell: object, *, bold: bool, width_twips: int, text: str = "") -> None:
    """Viền từng ô + nền + độ rộng cột theo bảng gốc (tcBorders single 1D3652)."""
    tc_pr = cell._tc.get_or_add_tcPr()

    borders = OxmlElement("w:tcBorders")
    for edge in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "6")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), _TABLE_BORDER)
        borders.append(el)
    tc_pr.append(borders)

    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "FFFFFF")
    tc_pr.append(shd)

    tc_w = OxmlElement("w:tcW")
    tc_w.set(qn("w:w"), str(width_twips))
    tc_w.set(qn("w:type"), "dxa")
    tc_pr.append(tc_w)

    if bold:
        for paragraph in cell.paragraphs:
            for run in paragraph.runs:
                run.bold = True
    if text.strip() == "Critical":
        for paragraph in cell.paragraphs:
            for run in paragraph.runs:
                run.bold = True
                run.font.color.rgb = _COLOR_STATUS


def _render_table(doc: Document, data: PatchTuesdayReportData) -> None:
    rows = len(data.table_rows) + 1
    table = doc.add_table(rows=rows, cols=4)

    # bảng chiếm toàn chiều ngang + ô giãn tối thiểu như gốc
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
            if index == 1 and str(value).startswith("CVE-"):
                # cột CVE ID: hyperlink theo rStyle Hyperlink như bảng gốc
                para = cell.paragraphs[0]
                for run in list(para.runs):
                    run._r.getparent().remove(run._r)
                _append_hyperlink(para, str(value), _msrc_url(str(value)), use_hyperlink_style=True)
            _style_table_cell(cell, bold=False, width_twips=_TABLE_COL_WIDTHS[index], text=str(value))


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
    _add_runs_paragraph(doc, _summary_intro_parts(data), line=_LINE_1_5)
    for label, count in data.breakdown:
        if count:
            _add_paragraph(
                doc,
                f"{count} lỗ hổng {label}",
                line=_LINE_TIGHT,
                num_id=_NUMID_BREAKDOWN,
                space_after_pt=8.0,  # bản gốc để space_after 8pt giữa các dòng nhóm
            )
    for prefix, cves in _alert_sentences(data):
        _alert_paragraph(doc, prefix, cves)

    _add_paragraph(doc, "Mô tả về lỗ hổng", bold=True, justify=False)
    for dive in deep_dives:
        _render_deep_dive(doc, dive, exploited=data.exploited)

    _add_paragraph(
        doc,
        f"Danh sách tổng hợp {data.total_count} lỗ hổng của Microsoft và các lỗ hổng "
        f"của bên thứ ba được công bố trong Patch Tuesday tháng {data.month_label}:",
        bold=True,
        color=_COLOR_STATUS,  # gốc dùng EE0000 cho dòng dẫn bảng
    )
    _render_table(doc, data)

    doc.save(str(out_path))
    return out_path
