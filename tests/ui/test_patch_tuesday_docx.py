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

    assert TEMPLATE.is_file(), "chạy scripts/make_patch_tuesday_template.py để sinh template"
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
