"""Sinh template .docx cho báo cáo Patch Tuesday từ file gốc 04/2026.

Giữ nguyên styles.xml / numbering.xml (font, Normal justify 1.5, ListParagraph)
của báo cáo gốc — chính là "di sản layout" mà renderer kế thừa — và xóa sạch
nội dung body. Chạy lại bất cứ lúc nào:

    uv run python scripts/reports/templates/make_patch_tuesday_template.py
"""

from __future__ import annotations

import shutil
from pathlib import Path

from docx import Document

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
ORIGINAL = PROJECT_ROOT / "examples" / "MTI_1504202601_Thông_tin_về_các_bản_vá_lỗi_Patch_Tuesday_Microsoft.docx"
TEMPLATE = PROJECT_ROOT / "templates" / "reports" / "patch_tuesday_template.docx"


def strip_body(doc: Document) -> None:
    """Xóa mọi paragraph/table của body, giữ sectPr (khuôn trang)."""
    from docx.oxml.ns import qn

    body = doc.element.body
    for child in list(body):
        if child.tag == qn("w:sectPr"):
            continue
        body.remove(child)


def main() -> int:
    if not ORIGINAL.is_file():
        raise SystemExit(f"Không tìm thấy file gốc: {ORIGINAL}")

    TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ORIGINAL, TEMPLATE)

    doc = Document(str(TEMPLATE))
    strip_body(doc)
    doc.save(str(TEMPLATE))

    verify = Document(str(TEMPLATE))
    remaining = [p.text for p in verify.paragraphs if p.text.strip()]
    print(f"Template: {TEMPLATE}")
    print(f"  tables: {len(verify.tables)} | paragraph còn sót: {remaining[:3]}")
    print(f"  styles còn: {sorted({s.name for s in verify.styles if s.name in ('Normal', 'ListParagraph')})}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
