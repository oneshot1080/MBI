"""Tests for quick_alert_template.docx and render_mongodb_patch_report."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from docx.enum.text import WD_ALIGN_PARAGRAPH

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = PROJECT_ROOT / "templates" / "reports" / "quick_alert_template.docx"
FIXTURES = Path(__file__).parent.parent / "fixtures"
CVE_SAMPLES = FIXTURES / "mongodb_cve_samples.json"


def _rgb(run) -> tuple[int, int, int] | None:
    rgb = run.font.color.rgb
    if rgb is None:
        return None
    return (rgb[0], rgb[1], rgb[2])


def test_quick_alert_template_exists_and_preserves_landscape_and_styles() -> None:
    from docx import Document

    assert TEMPLATE.is_file(), "chạy scripts/reports/templates/make_quick_alert_template.py để sinh template"
    doc = Document(str(TEMPLATE))

    assert len(doc.tables) == 0
    assert len([p for p in doc.paragraphs if p.text.strip()]) == 0

    style_names = {s.name for s in doc.styles}
    assert "Normal" in style_names
    assert "Normal (Web)" in style_names
    assert any(n in style_names for n in ("List Paragraph", "ListParagraph"))
    assert "Table Grid" in style_names

    section = doc.sections[0]
    assert section.page_width > section.page_height  # Landscape


def test_render_mongodb_patch_report_layout(tmp_path: Path) -> None:
    from docx import Document

    from ui._lib.report_generator.mongodb_patch import build_report_data, parse_cve_json
    from ui._lib.report_generator.mongodb_patch_docx import render_mongodb_patch_report

    samples = json.loads(CVE_SAMPLES.read_text(encoding="utf-8"))
    records = [
        parse_cve_json(samples["CVE-2026-118383"]),
        parse_cve_json(samples["CVE-2026-120824"]),
    ]
    data = build_report_data(
        records,
        release_version="9.0.7",
        publish_date="2026-11-10",
        report_code="MTI-1111202601",
    )
    drafted = {
        "summary_impact": "thực thi mã từ xa, leo thang đặc quyền hoặc gây từ chối dịch vụ",
        "items": [
            {
                "cve_id": "CVE-2026-118383",
                "ten_lo_hong": "Lỗ hổng thực thi mã từ xa (RCE) trên MongoDB Server.",
                "mo_ta": "Lỗ hổng cho phép tin tặc không cần xác thực kích hoạt lỗi use-after-free trên replica set primary để thực thi mã từ xa.",
            },
            {
                "cve_id": "CVE-2026-120824",
                "ten_lo_hong": "Lỗ hổng thực thi mã từ xa (RCE) trên MongoDB Server.",
                "mo_ta": "Lỗ hổng cho phép tin tặc đã xác thực kích hoạt lỗi use-after-free khi kiểm tra time-series bucket để thực thi mã từ xa.",
            },
        ],
    }

    out_file = render_mongodb_patch_report(data, drafted, TEMPLATE, tmp_path / "mongodb_alert.docx")
    assert out_file.is_file()

    doc = Document(str(out_file))
    paras = doc.paragraphs

    # 1. Title: bold 14pt màu vàng FFC000 (255, 192, 0)
    assert paras[0].text == "[MTI-1111202601] Cảnh báo nhanh về các lỗ hổng mới trên MongoDB"
    assert paras[0].runs[0].bold
    assert paras[0].runs[0].font.size.pt == 14.0
    assert _rgb(paras[0].runs[0]) == (255, 192, 0)

    # 2. Tóm tắt cảnh báo
    assert paras[1].text == "Tóm tắt cảnh báo"
    assert paras[1].runs[0].bold

    # 3. Đoạn mở đầu: Normal (Web), first_line_indent 36pt, TT.ATTT xanh (77,148,217), Cao (255,0,0), Nghiêm trọng (192,0,0)
    summary_p = paras[2]
    assert summary_p.style.name == "Normal (Web)"
    assert abs(summary_p.paragraph_format.first_line_indent.pt - 36.0) < 0.5
    assert summary_p.runs[0].text == "TT.ATTT "
    assert _rgb(summary_p.runs[0]) == (77, 148, 217)
    cao_run = next(r for r in summary_p.runs if r.text == "Cao")
    assert cao_run.bold and _rgb(cao_run) == (255, 0, 0)
    nt_run = next(r for r in summary_p.runs if r.text == "Nghiêm trọng")
    assert nt_run.bold and _rgb(nt_run) == (192, 0, 0)
    assert "thực thi mã từ xa, leo thang đặc quyền hoặc gây từ chối dịch vụ" in summary_p.text

    # 4. Bảng mô tả lỗ hổng (5 cột, header + 2 dòng)
    assert paras[3].text == "Bảng mô tả lỗ hổng"
    assert len(doc.tables) == 1
    table = doc.tables[0]
    assert len(table.columns) == 5
    assert len(table.rows) == 3
    assert [c.text for c in table.rows[0].cells] == [
        "Mã CVE",
        "Mức độ nghiêm trọng",
        "Mô tả",
        "Phiên bản bị ảnh hưởng",
        "Đường dẫn tham khảo",
    ]

    # Row 1: Critical CVE-2026-118383
    r1 = table.rows[1].cells
    assert r1[0].text == "CVE-2026-118383"
    assert r1[0].paragraphs[0].runs[0].bold
    assert r1[0].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert r1[1].text == "Nghiêm trọng"
    assert _rgb(r1[1].paragraphs[0].runs[0]) == (192, 0, 0)
    assert len(r1[2].paragraphs) == 2
    assert r1[2].paragraphs[0].text == "Tên lỗ hổng: Lỗ hổng thực thi mã từ xa (RCE) trên MongoDB Server."
    assert r1[2].paragraphs[1].text.startswith("Lỗ hổng cho phép tin tặc")
    assert "MongoDB Server:" in r1[3].text
    assert "Từ 9.0.0 đến 9.0.6" in r1[3].text
    assert "Từ 4.4.0 đến 4.4.31" in r1[3].text

    # Row 2: High CVE-2026-120824
    r2 = table.rows[2].cells
    assert r2[1].text == "Cao"
    assert _rgb(r2[2 - 1].paragraphs[0].runs[0]) == (255, 0, 0)

    # Hyperlink "Tại đây" ở cột 4
    with zipfile.ZipFile(out_file) as zf:
        rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")
        doc_xml = zf.read("word/document.xml").decode("utf-8")
    assert "https://www.cve.org/CVERecord?id=CVE-2026-118383" in rels_xml
    assert "Tại đây" in doc_xml

    # 5. Khuyến cáo thực hiện + List Paragraph numId=13 (ilvl=0 và ilvl=1)
    texts = [p.text for p in paras]
    assert "Khuyến cáo thực hiện" in texts
    rec_lead = next(p for p in paras if "Quản trị viên thực hiện cập nhật" in p.text)
    assert '<w:numId w:val="13"/>' in rec_lead._p.xml
    assert '<w:ilvl w:val="0"/>' in rec_lead._p.xml
    branch_bullet = next(p for p in paras if p.text == "Từ 9.0.7 trở lên")
    assert '<w:numId w:val="13"/>' in branch_bullet._p.xml
    assert '<w:ilvl w:val="1"/>' in branch_bullet._p.xml
