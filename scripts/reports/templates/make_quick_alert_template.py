"""Sinh template .docx cho báo cáo Cảnh báo nhanh (Quick Alert) từ file mẫu WordCraft.

Giữ nguyên sectPr (khổ ngang Landscape A4 + header/footer), styles.xml và
numbering.xml (numId=13) của báo cáo gốc và xóa sạch nội dung body.
Chạy:
    uv run python scripts/reports/templates/make_quick_alert_template.py
"""

from __future__ import annotations

import shutil
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
DEFAULT_ORIGINAL = Path(
    "/home/nguyenluu/.var/app/ai.storyteller.wordcraft/config/wordcraft/Templates/"
    "[MTI-1303202601] Cảnh báo nhanh về các lỗ hổng mới.docx"
)
TEMPLATE = PROJECT_ROOT / "templates" / "reports" / "quick_alert_template.docx"


def strip_body(doc: Document) -> None:
    """Xóa mọi paragraph/table của body, giữ sectPr (khuôn trang ngang + header/footer)."""
    body = doc.element.body
    for child in list(body):
        if child.tag == qn("w:sectPr"):
            continue
        body.remove(child)


def main() -> int:
    if not DEFAULT_ORIGINAL.is_file():
        raise SystemExit(f"Không tìm thấy file gốc: {DEFAULT_ORIGINAL}")

    TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DEFAULT_ORIGINAL, TEMPLATE)

    doc = Document(str(TEMPLATE))
    strip_body(doc)
    doc.save(str(TEMPLATE))

    verify = Document(str(TEMPLATE))
    remaining = [p.text for p in verify.paragraphs if p.text.strip()]
    print(f"Template: {TEMPLATE}")
    print(f"  tables: {len(verify.tables)} | paragraph còn sót: {remaining[:3]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
