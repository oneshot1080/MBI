"""Fortinet PSIRT docx renderer: khuôn layout dùng lại template Patch Tuesday."""

from __future__ import annotations

from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = PROJECT_ROOT / "templates" / "reports" / "patch_tuesday_template.docx"

pytestmark = pytest.mark.skipif(
    not TEMPLATE.is_file(),
    reason="cần templates/reports/patch_tuesday_template.docx (sinh từ bản gốc 04/2026)",
)


def _report_data():
    from ui._lib.report_generator.fortinet_patch import build_report_data

    advisories = [
        _adv("CVE-2026-126170", "9.8", "Critical", "Unauthenticated"),
        _adv("CVE-2026-126253", "9.3", "Critical", "Unauthenticated"),
        _adv("CVE-2026-126219", "7.6", "High", "Authenticated"),
    ]
    return build_report_data(advisories, publish_date="2026-11-10", report_code="MTI-1011202602")


def _adv(cve: str, cvss: str, severity: str, attack: str):
    from ui._lib.report_generator.fortinet_patch import FortinetAdvisory

    return FortinetAdvisory(
        fgir="FG-IR-26-219",
        title="JSON Injection in JRPC API",
        cve=cve,
        severity=severity,
        cvss3=cvss,
        attack_type=attack,
        known_exploited="No",
        products=["FortiManager 7.6.0"],
        published="Nov 10, 2026",
        affected_versions=["FortiManager 7.6: 7.6.0 through 7.6.7 → Upgrade to 7.6.8 or above"],
    )


def _dives(data):
    return [
        {
            "cve_id": ev.cve_id,
            "title_vi": f"Lỗ hổng thực thi mã từ xa trên FortiManager ({ev.cve_id})",
            "cvss": ev.cvss3,
            "khai_thac_thanh_cong": "Khai thác lỗ hổng thành công, tin tặc có thể thực thi mã từ xa trên thiết bị Fortinet bị ảnh hưởng.",
            "nguyen_nhan": [],
            "dieu_kien": ["Hệ thống đang sử dụng sản phẩm Fortinet trong phiên bản bị ảnh hưởng."],
            "phien_ban": list(ev.affected_products),
            "khuyen_cao": "Nâng cấp lên phiên bản đã vá theo khuyến cáo của Fortinet từ trang chủ FortiGuard PSIRT.",
            "link": "https://www.fortiguard.com/psirt/FG-IR-26-219",
        }
        for ev in data.deep_dive_evidence
    ]


def test_render_fortinet_patch_report_layout(tmp_path: Path) -> None:
    from docx import Document

    from ui._lib.report_generator.fortinet_patch_docx import render_fortinet_patch_report

    data = _report_data()
    out = render_fortinet_patch_report(data, _dives(data), TEMPLATE, tmp_path / "fortinet.docx")
    doc = Document(str(out))
    texts = [p.text for p in doc.paragraphs]

    assert data.title in texts
    assert "Tóm tắt cảnh báo" in texts
    intro = next(t for t in texts if t.startswith("TT.ATTT"))
    assert "Fortinet" in intro and "3" in intro
    assert any("2 advisory mức Critical" in t for t in texts)
    assert any(t.startswith("Có 02 lỗ hổng được đánh giá mức Critical") for t in texts)
    assert any("CVE-2026-126170" in t and "CVE-2026-126253" in t for t in texts)
    assert any(t.startswith("Danh sách tổng hợp 3 advisory") for t in texts)

    # bảng 6 cột, đủ 4 dòng (header + 3 advisory)
    assert len(doc.tables) == 1
    table = doc.tables[0]
    assert len(table.columns) == 6
    assert len(table.rows) == 4
    assert table.rows[0].cells[0].text == "CVE ID"
    assert table.rows[1].cells[0].text == "CVE-2026-126170"


def test_render_groups_phien_ban_by_product(tmp_path: Path) -> None:
    from docx import Document

    from ui._lib.report_generator.fortinet_patch_docx import render_fortinet_patch_report

    data = _report_data()
    dives = _dives(data)
    dives[0]["phien_ban"] = [
        "FortiManager 8.0: 8.0.0 – 8.0.2",
        "FortiManager 7.6: 7.6.0 – 7.6.7",
        "FortiOS 7.6: 7.6.0 – 7.6.7",
        "FortiSASE-Sovereign 26.2: 26.2 mọi phiên bản",
    ]
    out = render_fortinet_patch_report(data, dives, TEMPLATE, tmp_path / "fortinet.docx")
    doc = Document(str(out))
    texts = [p.text for p in doc.paragraphs]
    i = texts.index("Phiên bản bị ảnh hưởng")
    block = texts[i + 1 : i + 8]
    assert block[0] == "FortiManager"
    assert block[1] == "■ 8.0.0 đến 8.0.2"
    assert block[2] == "■ 7.6.0 đến 7.6.7"
    assert block[3] == "FortiOS"
    assert block[4] == "■ 7.6.0 đến 7.6.7"
    assert block[5] == "FortiSASE-Sovereign"
    assert block[6] == "■ mọi phiên bản thuộc nhánh 26.2"
    # dòng sản phẩm: bullet 1440tw từ numbering def (không có ind trực tiếp);
    # dòng nhánh: thụt trực tiếp 1800tw
    assert doc.paragraphs[i + 1].paragraph_format.left_indent is None
    branch = doc.paragraphs[i + 2].paragraph_format.left_indent
    assert int(branch.twips) == 1800


def test_render_flat_falls_back_on_unparsable_phien_ban(tmp_path: Path) -> None:
    from docx import Document

    from ui._lib.report_generator.fortinet_patch_docx import render_fortinet_patch_report

    data = _report_data()
    dives = _dives(data)
    dives[0]["phien_ban"] = ["Windows Server 2012 | 2012 R2 (bao gồm Server Core installation)"]
    out = render_fortinet_patch_report(data, dives, TEMPLATE, tmp_path / "fortinet.docx")
    doc = Document(str(out))
    texts = [p.text for p in doc.paragraphs]
    # dòng không khớp cấu trúc -> render phẳng nguyên văn
    assert "Windows Server 2012 | 2012 R2 (bao gồm Server Core installation)" in texts


def test_render_fortinet_patch_report_hyperlink_and_table(tmp_path: Path) -> None:
    from docx import Document
    from ui._lib.report_generator.fortinet_patch_docx import render_fortinet_patch_report

    data = _report_data()
    out = render_fortinet_patch_report(data, _dives(data), TEMPLATE, tmp_path / "fortinet.docx")

    import zipfile

    with zipfile.ZipFile(out) as z:
        doc_xml = z.read("word/document.xml")
        rels = z.read("word/_rels/document.xml.rels")
    assert b"fortiguard.com" in rels
    assert doc_xml.count(b'rStyle w:val="Hyperlink"') >= 3  # 2 deep dives + 3 CVE bảng
