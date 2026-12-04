"""Sinh và kiểm định báo cáo Cảnh báo nhanh MongoDB 9.0.7 bằng wordcraft-cli.

Chạy:
    uv run python scripts/acceptance/reproduce_mongodb_patch.py

Đầu ra trong data/mti/reports/mongodb-patch/9.0.7/:
- MTI_1111202601_Canh_bao_nhanh_MongoDB_9.0.7.docx — bản báo cáo sinh tự động
- drafted.json — nội dung LLM biên tập cho 8 CVE mức Cao & Nghiêm trọng
- comparison.json — chỉ số kiểm định cấu trúc/màu/bảng so với mẫu chuẩn WordCraft
- page_XXX.png & page_XXX_side_by_side.png — ảnh render từng trang để người dùng duyệt
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
TEMPLATE = PROJECT_ROOT / "templates" / "reports" / "quick_alert_template.docx"
REFERENCE_DOCX = Path(
    "/home/nguyenluu/.var/app/ai.storyteller.wordcraft/config/wordcraft/Templates/"
    "[MTI-1303202601] Cảnh báo nhanh về các lỗ hổng mới.docx"
)
CACHE_DIR = PROJECT_ROOT / "data" / "mti" / "mongodb-cache"
RELEASE_VERSION = "9.0.7"
REPORT_CODE = "MTI-1111202601"
OUT_DIR = PROJECT_ROOT / "data" / "mti" / "reports" / "mongodb-patch" / RELEASE_VERSION

_GOLD = (255, 192, 0)
_BLUE_TAG = (77, 148, 217)
_RED_HIGH = (255, 0, 0)
_RED_CRIT = (192, 0, 0)
_EXPECTED_TABLE_HEADER = [
    "Mã CVE",
    "Mức độ nghiêm trọng",
    "Mô tả",
    "Phiên bản bị ảnh hưởng",
    "Đường dẫn tham khảo",
]


def _paras(inspect: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for b in inspect.get("blocks", []) if b.get("type") == "paragraph"]


def _tables(inspect: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for b in inspect.get("blocks", []) if b.get("type") == "table"]


def _colors_in(block: dict[str, Any]) -> list[tuple[int, int, int]]:
    out: list[tuple[int, int, int]] = []
    for r in block.get("runs") or []:
        c = (r.get("props") or {}).get("color") or {}
        if c.get("Rgb"):
            out.append(tuple(c["Rgb"]))
    return out


def compare_quick_alert_inspects(reference: dict[str, Any], generated: dict[str, Any]) -> dict[str, Any]:
    """Đối chiếu báo cáo sinh ra với khuôn chuẩn Cảnh báo nhanh (12 hạng mục)."""
    diffs: list[dict[str, str]] = []
    details: dict[str, Any] = {}

    def _check(name: str, ok: bool, note: str = "") -> None:
        if not ok:
            diffs.append({"check": name, "note": note})

    g_paras = _paras(generated)
    g_texts = [p.get("text", "").strip() for p in g_paras]
    g_tables = _tables(generated)

    # 1. Khổ trang ngang Landscape A4
    sec_props = ((generated.get("sections") or [{}])[0]).get("props") or {}
    is_landscape = bool(sec_props.get("landscape")) and float(sec_props.get("pageW") or 0) > float(
        sec_props.get("pageH") or 0
    )
    _check("landscape", is_landscape, f"section props={sec_props}")

    # 2. Title format & màu vàng FFC000
    title_block = g_paras[0] if g_paras else {}
    title_text = title_block.get("text", "").strip()
    _check(
        "title_prefix",
        title_text.startswith("[MTI-") and "Cảnh báo nhanh về các lỗ hổng mới trên" in title_text,
        f"title={title_text!r}",
    )
    _check("title_gold", _GOLD in _colors_in(title_block), f"colors={_colors_in(title_block)}")

    # 3. Heading Tóm tắt cảnh báo
    _check("summary_heading", "Tóm tắt cảnh báo" in g_texts, "thiếu heading Tóm tắt cảnh báo")

    # 4-5. Đoạn mở đầu TT.ATTT (style NormalWeb, indentFirst=36.0, màu xanh + đỏ)
    intro_block = next((p for p in g_paras if p.get("text", "").startswith("TT.ATTT")), None)
    intro_props = (intro_block or {}).get("props") or {}
    _check(
        "summary_intro_style_indent",
        bool(intro_block)
        and intro_block.get("style") in ("NormalWeb", "Normal (Web)")
        and abs(float(intro_props.get("indentFirst") or 0.0) - 36.0) < 0.5,
        f"style={intro_block.get('style') if intro_block else None}, indentFirst={intro_props.get('indentFirst')}",
    )
    intro_colors = _colors_in(intro_block or {})
    _check(
        "summary_intro_colors",
        _BLUE_TAG in intro_colors and (_RED_HIGH in intro_colors or _RED_CRIT in intro_colors),
        f"intro_colors={intro_colors}",
    )

    # 6. Heading Bảng mô tả lỗ hổng
    _check("table_heading", "Bảng mô tả lỗ hổng" in g_texts, "thiếu heading Bảng mô tả lỗ hổng")

    # 7-8. Cấu trúc bảng 5 cột & nội dung các ô
    has_5col_table = (
        len(g_tables) == 1
        and g_tables[0].get("cols") == 5
        and (g_tables[0].get("cells") or [[]])[0] == _EXPECTED_TABLE_HEADER
    )
    _check("table_header_5cols", has_5col_table, "bảng không đúng 5 cột chuẩn")

    data_rows = (g_tables[0].get("cells") or [])[1:] if g_tables else []
    details["table_rows"] = len(data_rows)
    cells_ok = bool(data_rows) and all(
        row[0].startswith("CVE-")
        and row[1] in ("Nghiêm trọng", "Cao")
        and row[2].startswith("Tên lỗ hổng:")
        and "\n" in row[2]
        and "Từ " in row[3]
        and row[4] == "Tại đây"
        for row in data_rows
    )
    _check("table_cells_content", cells_ok, "nội dung ô trong bảng chưa đúng khuôn")

    # 9. Heading Khuyến cáo thực hiện
    _check("recommendation_heading", "Khuyến cáo thực hiện" in g_texts, "thiếu heading Khuyến cáo thực hiện")

    # 10-11. ListParagraph numId=13 level 0 và level 1
    lead_bullet = next(
        (
            p
            for p in g_paras
            if "Quản trị viên thực hiện cập nhật" in p.get("text", "")
            and ((p.get("props") or {}).get("numbering") or {}).get("num") == 13
            and ((p.get("props") or {}).get("numbering") or {}).get("level") == 0
        ),
        None,
    )
    _check("recommendation_lead_num13_l0", lead_bullet is not None, "thiếu bullet cấp 0 numId=13")

    sub_bullets = [
        p
        for p in g_paras
        if p.get("text", "").startswith("Từ ")
        and ((p.get("props") or {}).get("numbering") or {}).get("num") == 13
        and ((p.get("props") or {}).get("numbering") or {}).get("level") == 1
    ]
    _check("recommendation_bullets_num13_l1", len(sub_bullets) >= 1, "thiếu bullet cấp 1 numId=13")

    checks_total = 11
    passed = checks_total - len(diffs)
    return {
        "similarity": round(passed / checks_total, 4),
        "diffs": diffs,
        "details": details,
    }


def _wordcraft(*args: str) -> str:
    return subprocess.run(["wordcraft-cli", *args], check=True, capture_output=True, text=True).stdout


async def _draft(records: list[Any], profile_id: str = "mti") -> dict[str, Any]:
    from ui._lib.report_generator.ai_adapters import ApiDraftingAdapter

    adapter = ApiDraftingAdapter()
    return await adapter.draft_mongodb_patch(records, profile_id=profile_id)


def _render_pages(docx_path: Path, ref_path: Path, out_dir: Path, gen_pages: int, ref_pages: int) -> list[str]:
    from PIL import Image

    rendered: list[str] = []
    for page in range(1, gen_pages + 1):
        png_path = out_dir / f"page_{page:03d}.png"
        _wordcraft("render", str(docx_path), str(png_path), "--page", str(page))
        rendered.append(str(png_path))

        if page <= ref_pages and ref_path.is_file():
            ref_png = out_dir / f"ref_{page:03d}.png"
            _wordcraft("render", str(ref_path), str(ref_png), "--page", str(page))
            left, right = Image.open(ref_png), Image.open(png_path)
            height = max(left.height, right.height)
            combined = Image.new("RGB", (left.width + right.width, height), "white")
            combined.paste(left, (0, 0))
            combined.paste(right, (left.width, 0))
            side_path = out_dir / f"page_{page:03d}_side_by_side.png"
            combined.save(side_path)
            ref_png.unlink()
    return rendered


def main() -> int:
    import asyncio
    import sys

    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))

    from mbi.local_runtime import load_dotenv
    from ui._lib.report_generator.mongodb_patch import build_report_data, fetch_mongodb_release_cves
    from ui._lib.report_generator.mongodb_patch_docx import render_mongodb_patch_report

    load_dotenv(PROJECT_ROOT / ".env", os.environ)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    print(f"[1/5] Fetch MongoDB Release Notes & CVE records cho bản {RELEASE_VERSION} ...")
    ver, pub_iso, records = fetch_mongodb_release_cves(
        release_version=RELEASE_VERSION,
        cache_dir=CACHE_DIR,
    )
    report = build_report_data(
        records,
        release_version=ver,
        publish_date=pub_iso,
        report_code=REPORT_CODE,
    )
    print(
        f"      release={ver} ({pub_iso}) | tổng CVE={report.total_cve_count} | "
        f"Cao & Nghiêm trọng (CVSS v3.1)={report.filtered_count}"
    )

    draft_cache = OUT_DIR / "drafted.json"
    if draft_cache.is_file() and os.environ.get("REPRO_REUSE_DRAFT") == "1":
        drafted = json.loads(draft_cache.read_text(encoding="utf-8"))
        print("[2/5] Tái dùng drafted.json (REPRO_REUSE_DRAFT=1)")
    else:
        print("[2/5] LLM biên tập mô tả tiếng Việt cho các CVE ...")
        drafted = asyncio.run(_draft(report.cve_records))
        draft_cache.write_text(json.dumps(drafted, ensure_ascii=False, indent=2), encoding="utf-8")

    out_docx = OUT_DIR / f"{REPORT_CODE}_Canh_bao_nhanh_MongoDB_{ver}.docx"
    print(f"[3/5] Render file .docx: {out_docx.name} ...")
    render_mongodb_patch_report(report, drafted, TEMPLATE, out_docx)

    print("[4/5] Kiểm định bằng wordcraft-cli inspect ...")
    ref_inspect = json.loads(_wordcraft("inspect", str(REFERENCE_DOCX))) if REFERENCE_DOCX.is_file() else {}
    gen_inspect = json.loads(_wordcraft("inspect", str(out_docx)))
    comparison = compare_quick_alert_inspects(ref_inspect, gen_inspect)
    (OUT_DIR / "comparison.json").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"      similarity: {comparison['similarity']} | diffs: {comparison['diffs']}")

    print("[5/5] Render PNG từng trang bằng wordcraft-cli render ...")
    pages = _render_pages(
        out_docx,
        REFERENCE_DOCX,
        OUT_DIR,
        gen_pages=int(gen_inspect.get("pages", 1)),
        ref_pages=int(ref_inspect.get("pages", 1)),
    )
    print(f"      Đã xuất {len(pages)} trang PNG tại {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
