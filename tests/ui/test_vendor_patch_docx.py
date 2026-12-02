"""Unit tests for render_vendor_patch_report and Patch-Tuesday-style DOCX output."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from ui._lib.report_generator.vendor_patch_docx import (
    REL_NS,
    W,
    render_vendor_patch_report,
    sanitize_patch_style_text,
)

_TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "reports" / "mti_patch_template.docx"


def test_sanitize_patch_style_text_removes_semicolons_and_long_dashes() -> None:
    raw = "Lỗ hổng trên API; cho phép leo thang đặc quyền — mức Nghiêm trọng – cần cập nhật"
    cleaned = sanitize_patch_style_text(raw)
    assert ";" not in cleaned
    assert "—" not in cleaned
    assert "–" not in cleaned
    assert "Lỗ hổng trên API, cho phép leo thang đặc quyền - mức Nghiêm trọng - cần cập nhật" == cleaned


def test_render_vendor_patch_report_builds_valid_docx_with_hyperlinks_and_colors(tmp_path: Path) -> None:
    spec = {
        "output_filename": "[MTI-0212202601] Thông tin về các bản vá lỗi bảo mật HPE tháng 11_2026.docx",
        "title": "[MTI-0212202601] Thông tin về các bản vá lỗi bảo mật HPE tháng 11/2026",
        "advisory_name": "bản tin bảo mật HPESBNW05031",
        "vendor": "HPE",
        "publish_date": "ngày 18/11/2026",
        "total_cves": 2,
        "categories": [
            "1 lỗ hổng Remote Code Execution",
            "1 lỗ hổng Security Feature Bypass",
        ],
        "callouts": [
            "Có 01 lỗ hổng được công bố đang được khai thác tích cực ngoài thực tế là: CVE-2026-137285."
        ],
        "detailed_cves": [
            {
                "cve_id": "CVE-2026-137285",
                "title": "Lỗ hổng thông tin xác thực mã hóa cứng trên HPE Central On-Premises; bản 2.5.8.12",
                "cvss_version": "CVSSv3.1",
                "cvss_score": "10.0",
                "impact": "Tin tặc có thể chiếm toàn quyền quản trị thiết bị — không cần xác thực.",
                "description_paragraphs": [
                    "Lỗi cho phép tin tặc đăng nhập SSH bằng tài khoản mặc định."
                ],
                "conditions": ["Hệ thống sử dụng HPE Central On-Premises từ 2.5.8.12 trở xuống."],
                "affected_products": [{"product": "HPE Central On-Premises", "versions": ["Từ 2.5.8.0 đến trước 2.5.8.13"]}],
                "recommendations": {
                    "lead_line": "Quản trị viên hệ thống thực hiện cập nhật lên các phiên bản khắc phục sau:",
                    "fixed_products": [{"product": "HPE Central On-Premises", "versions": ["2.5.8.13 trở lên"]}],
                    "extra_actions": [],
                    "mitigations": ["Giới hạn truy cập cổng quản trị vào VLAN riêng."],
                },
                "references": [
                    "https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us;v=1--a",
                ],
            }
        ],
        "table_heading": "Danh sách tổng hợp 2 lỗ hổng của HPE được công bố trong đợt bản vá bảo mật tháng 11/2026:",
        "table_headers": ["Sản phẩm", "CVE ID", "Lỗ hổng", "Mức độ"],
        "table_rows": [
            [
                "HPE Central On-Premises",
                {"text": "CVE-2026-137285", "url": "https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us"},
                "Lỗ hổng thông tin xác thực mã hóa cứng",
                "Nghiêm trọng (10.0)",
            ],
            [
                "HPE Central On-Premises",
                {"text": "CVE-2026-137286", "url": "https://www.cve.org/CVERecord?id=CVE-2026-137286"},
                "Lỗ hổng tiêm lệnh hệ điều hành",
                "Cao (8.8)",
            ],
        ],
    }

    out_path = tmp_path / "vendor_patch_out.docx"
    render_vendor_patch_report(spec, _TEMPLATE, out_path)
    assert out_path.exists()

    with zipfile.ZipFile(out_path, "r") as zin:
        doc_root = ET.fromstring(zin.read("word/document.xml"))
        rels_root = ET.fromstring(zin.read("word/_rels/document.xml.rels"))

    full_text = "".join(t.text or "" for t in doc_root.iter(f"{W}t"))
    assert "CVE-2026-137285" in full_text
    assert "CVE-2026-137286" in full_text
    assert "Nghiêm trọng (10.0)" in full_text
    # Đảm bảo dấu ';' và '—' trong văn bản đã được dọn sạch, nhưng URL giữ nguyên ';v=1--a'
    assert "tài khoản mặc định." in full_text
    assert "—" not in full_text

    ext_targets = [
        rel.attrib.get("Target", "")
        for rel in rels_root.findall(f"{{{REL_NS}}}Relationship")
        if rel.attrib.get("TargetMode") == "External"
    ]
    assert "https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us;v=1--a" in ext_targets
    assert "https://www.cve.org/CVERecord?id=CVE-2026-137286" in ext_targets

    color_vals = {el.attrib.get(f"{W}val") for el in doc_root.iter(f"{W}color")}
    assert "C00000" in color_vals
    assert "FF0000" in color_vals
