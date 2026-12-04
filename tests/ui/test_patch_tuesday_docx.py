"""Patch Tuesday docx template derived from the April 2026 original."""

from __future__ import annotations

from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ORIGINAL_APRIL = PROJECT_ROOT / "examples" / "MTI_1504202601_Thông_tin_về_các_bản_vá_lỗi_Patch_Tuesday_Microsoft.docx"
TEMPLATE = PROJECT_ROOT / "templates" / "reports" / "patch_tuesday_template.docx"

pytestmark = pytest.mark.skipif(
    not ORIGINAL_APRIL.is_file(),
    reason="file gốc 04/2026 trong examples/ không có trên máy này",
)


def test_template_exists_and_opens_clean() -> None:
    from docx import Document

    assert TEMPLATE.is_file(), "chạy scripts/reports/templates/make_patch_tuesday_template.py để sinh template"
    doc = Document(str(TEMPLATE))

    # nội dung đã.strip sạch nhưng tài liệu hợp lệ
    assert len(doc.tables) == 0
    assert len([p for p in doc.paragraphs]) <= 3


def test_template_preserves_original_styles() -> None:
    from docx import Document

    doc = Document(str(TEMPLATE))
    style_names = {style.name for style in doc.styles}

    # 2 style của báo cáo gốc phải còn nguyên (ListParagraph hiển thị với tên builtin "List Paragraph")
    assert "Normal" in style_names
    assert any(name in style_names for name in ("ListParagraph", "List Paragraph"))


# ---------------------------------------------------------------- Task 4: renderer

from ui._lib.report_generator.patch_tuesday import (  # noqa: E402
    CveEvidence,
    PatchTuesdayReportData,
)
from ui._lib.report_generator.patch_tuesday_docx import render_patch_tuesday_report  # noqa: E402

RGB = {
    "title": (191, 144, 0),
    "summary_intro": (68, 114, 196),   # chuẩn 04/2026: xanh Office 4472C4
    "alert": (255, 0, 0),
    "cvss": (255, 0, 0),
}


def _rgb(run) -> tuple | None:
    rgb = run.font.color.rgb
    if rgb is None:
        return None
    return (rgb[0], rgb[1], rgb[2])


def _report_data(total: int = 2) -> PatchTuesdayReportData:
    return PatchTuesdayReportData(
        month_id="2026-Oct",
        month_label="10/2026",
        report_code="MTI-1410202601",
        title="[MTI-1410202601] Thông tin về các bản vá lỗi Patch Tuesday Microsoft tháng 10/2026",
        total_count=total,
        breakdown=[("Leo thang đặc quyền", 1), ("Remote Code Execution", 1)],
        disclosed=["CVE-2026-108398"],
        exploited=["CVE-2026-96951"],
        deep_dive_evidence=[
            CveEvidence(
                cve_id="CVE-2026-96951",
                title_en="Windows Shell Security Feature Bypass Vulnerability",
                description_html="<p>Command injection</p>",
                faq_html=["<p>MOTW</p>"],
                cvss3="8.8",
                severity="Important",
                impact="Security Feature Bypass",
                affected_products=["Windows Server 2022"],
                msrc_url="https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-96951",
            )
        ],
        table_rows=[
            ("Windows Shell", "CVE-2026-96951", "Windows Shell Security Feature Bypass Vulnerability", "Important"),
            ("Microsoft Office", "CVE-2026-70161", ".NET Elevation of Privilege Vulnerability", "Important"),
        ],
    )


def _deep_dives() -> list[dict]:
    return [
        {
            "cve_id": "CVE-2026-96951",
            "title_vi": "Lỗ hổng vượt qua biện pháp bảo mật trên Windows Shell",
            "cvss": "8.8",
            "khai_thac_thanh_cong": "Khai thác lỗ hổng thành công, tin tặc không cần xác thực có thể vượt qua cơ chế Mark of the Web trên hệ thống nạn nhân.",
            "nguyen_nhan": ["Lỗ hổng nằm trong Windows Shell do xử lý không đúng các phần tử đặc biệt trong lệnh."],
            "dieu_kien": ["Tin tặc cần lừa nạn nhân thao tác với nội dung độc hại."],
            "phien_ban": ["Windows Server 2019", "Windows 11"],
            "khuyen_cao": "Thực hiện bản vá Patch Tuesday tháng 10/2026 hoặc bản vá trực tiếp cho lỗ hổng từ trang chủ Microsoft.",
            "link": "https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-96951",
        }
    ]


def test_render_patch_tuesday_report_layout(tmp_path: Path) -> None:
    out = render_patch_tuesday_report(
        _report_data(), _deep_dives(), TEMPLATE, tmp_path / "bao_cao.docx"
    )
    assert isinstance(out, Path) and out.is_file()

    from docx import Document

    doc = Document(str(out))

    # 1. title: bold 14pt vàng BF9000
    first, *rest = doc.paragraphs
    assert first.text == "[MTI-1410202601] Thông tin về các bản vá lỗi Patch Tuesday Microsoft tháng 10/2026"
    title_run = first.runs[0]
    assert title_run.bold
    assert title_run.font.size.pt == 14.0
    assert _rgb(title_run) == RGB["title"]

    texts = [p.text for p in doc.paragraphs]
    styles = [p.style.name for p in doc.paragraphs]

    # 2. các heading bold
    for label in ("Tóm tắt cảnh báo", "Mô tả về lỗ hổng", "Phiên bản bị ảnh hưởng",
                  "Khuyến cáo thực hiện:", "Thông tin tham khảo:"):
        assert label in texts, f"thiếu {label}"

    # 3. câu dẫn nhập: chỉ "TT.ATTT" xanh, Patch Tuesday đậm, số tổng đỏ đậm,
    #    đuôi dẫn nhập danh sách nhóm, NBSP sau số, line 1.5 (không 1.15 nữa)
    intro = next(p for p in doc.paragraphs if p.text.startswith("TT.ATTT thông tin"))
    runs = intro.runs
    assert runs[0].text == "TT.ATTT" and _rgb(runs[0]) == RGB["summary_intro"]
    assert runs[2].text == "Patch Tuesday" and runs[2].bold
    total_run = runs[4]
    assert total_run.text == "2" and total_run.bold and _rgb(total_run) == RGB["alert"]
    intro_line_ok = "2\u00a0lỗ hổng của Microsoft được liệt kê trong danh sách này." in intro.text
    assert intro_line_ok
    assert intro.text.rstrip().endswith("Số lượng lỗ hổng của các nhóm như sau:")
    assert intro.runs[-1].bold  # đuôi dẫn nhập đậm
    assert intro.paragraph_format.line_spacing == 1.5
    # dòng đỏ trạng thái khai thác cho CVE nằm trong exploited
    status = next(p for p in doc.paragraphs if p.text.strip() == "Lỗ hổng đã được khai thác tích cực ngoài thực tế.")
    assert _rgb(status.runs[0]) == (238, 0, 0)

    # 4. dòng đỏ dẫn bảng tổng hợp (khuôn 04/2026)
    assert any(p.text.startswith("Danh sách tổng hợp 2 lỗ hổng của Microsoft và các lỗ hổng")
               for p in doc.paragraphs)

    # 4b. MỘT câu cảnh báo duy nhất (khuôn gốc), chỉ CVE đỏ đậm, chữ đen
    red = [p for p in doc.paragraphs if p.text.startswith("Có ")]
    assert len(red) == 1
    line = red[0]
    assert line.text.startswith("Có 02 lỗ hổng được công bố đang được khai thác tích cực ngoài thực tế là: ")
    assert "CVE-2026-108398" in line.text and "CVE-2026-96951" in line.text
    assert all(_rgb(r) != RGB["alert"] for r in line.runs[:1])
    # thụt lề trái 567 twips (28.35pt) như gốc
    assert abs(line.paragraph_format.left_indent.pt - 28.35) < 0.2
    # CVE là plain run đỏ đậm, KHÔNG hyperlink ngoài bảng
    assert len(line._p.xpath(".//w:hyperlink")) == 0
    red_cve_runs = [r for r in line.runs if r.text.startswith("CVE-")]
    assert len(red_cve_runs) == 2
    assert all(_rgb(r) == RGB["alert"] and r.bold for r in red_cve_runs)
    # header deep-dive KHÔNG hyperlink (hyperlink chỉ nằm trong bảng)
    cve_header = next(p for p in doc.paragraphs if p.text.startswith("CVE-2026-96951:"))
    assert len(cve_header._p.xpath(".//w:hyperlink")) == 0

    # 5. khối deep-dive theo khuôn ListParagraph
    assert "CVE-2026-96951: Lỗ hổng vượt qua biện pháp bảo mật trên Windows Shell" in texts
    # paragraph.text không bao gồm run trong w:hyperlink -> dò theo phần đuôi
    dive_head = next(p for p in doc.paragraphs if "Lỗ hổng vượt qua biện pháp bảo mật trên Windows Shell" in p.text)
    assert dive_head.runs[0].bold
    assert "List Paragraph" in styles
    assert "Điểm CVSSv3: 8.8" in texts and "Phân tích lỗ hổng:" in texts
    assert "Lỗ hổng nằm trong Windows Shell do xử lý không đúng" in " ".join(texts)
    assert "Windows Server 2019" in texts  # phiên bản
    assert "Thực hiện bản vá Patch Tuesday tháng 10/2026" in " ".join(texts)

    # 6. link MSRC là hyperlink thật (w:hyperlink + external rel)
    link_p = next(p for p in doc.paragraphs
                  if p.text.strip() == "https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-96951")
    assert link_p._p.xpath(".//w:hyperlink"), "link phải là w:hyperlink"
    assert link_p._p.xpath(".//w:u")  # gạch chân
    rels = [rel for rel in doc.part.rels.values() if rel.reltype.endswith("hyperlink")]
    assert any("CVE-2026-96951" in str(rel.target_ref) for rel in rels)
    cvss_p = next(p for p in doc.paragraphs if p.text.startswith("Điểm CVSSv3:"))
    assert _rgb(cvss_p.runs[0]) == RGB["cvss"] and cvss_p.runs[0].bold

    # 6b. numbering bullet + khoảng cách dòng theo khuôn gốc
    def _num_id(paragraph) -> int | None:
        import re as _re

        m = _re.search(r'<w:numId w:val="(\d+)"', paragraph._p.xml)
        return int(m.group(1)) if m else None

    breakdown_p = next(p for p in doc.paragraphs if p.text.startswith("1 lỗ hổng"))
    assert _num_id(breakdown_p) == 1
    assert breakdown_p.paragraph_format.line_spacing == 1.15
    assert breakdown_p.paragraph_format.space_after.pt == 8.0  # spacing gốc giữa các dòng nhóm
    assert _num_id(dive_head) == 2
    intro_p = next(p for p in doc.paragraphs if p.text.startswith("TT.ATTT") and p.paragraph_format.line_spacing == 1.5)
    assert intro_p is not None  # câu dẫn nhập là 1.5, toàn block tóm tắt khác 1.15
    mo_ta = next(p for p in doc.paragraphs if p.text == "Mô tả về lỗ hổng")
    assert mo_ta.alignment is None  # gốc căn trái, không justify

    # các label heading cùng cấp List Paragraph (khác "Phân tích lỗ hổng" không lệch lề)
    for label in ("Phiên bản bị ảnh hưởng", "Khuyến cáo thực hiện:", "Thông tin tham khảo:"):
        l_para = next(p for p in doc.paragraphs if p.text.strip() == label)
        phan_tich = next(p for p in doc.paragraphs if p.text.strip() == "Phân tích lỗ hổng:")
        assert l_para.style.name == phan_tich.style.name

    # 7b. nội dung bảng
    assert len(doc.tables) == 1
    table = doc.tables[0]
    # viền từng ô như gốc (tcBorders 1D3652), header bold, bảng full width
    tbl_xml = table._tbl.xml
    assert tbl_xml.count("1D3652") >= 12 * 4  # (header + 2 rows) * 4 cạnh
    assert '<w:tblW w:w="5000" w:type="pct"/>' in tbl_xml
    assert table.rows[0].cells[1].paragraphs[0].runs[0].bold
    assert [c.text for c in table.rows[0].cells] == ["Tag", "CVE ID", "CVE Title", "Severity"]
    assert len(table.rows) == 3
    assert table.rows[1].cells[1].text == "CVE-2026-96951"
    assert table.rows[2].cells[0].text == "Microsoft Office"


def test_render_skips_alert_lines_when_empty(tmp_path: Path) -> None:
    data = _report_data()
    data.disclosed = []
    data.exploited = []
    out = render_patch_tuesday_report(data, _deep_dives(), TEMPLATE, tmp_path / "khong_doc.docx")

    from docx import Document

    doc = Document(str(out))
    assert not [p for p in doc.paragraphs if p.text.startswith("Có ")]
