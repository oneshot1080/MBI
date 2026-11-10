"""Tái tạo báo cáo Patch Tuesday 04/2026 từ dữ liệu MSRC để nghiệm thu module.

Chạy:  uv run python scripts/reproduce_patch_tuesday_april.py

Đầu ra trong data/mti/reports/patch-tuesday/2026-Apr/:
- MTI_1504202601_reproduced.docx — bản máy sinh theo module
- comparison.json — chỉ số khớp máy giữa bản gốc và bản tái tạo
- page_XXX_side_by_side.png — từng trang gốc (trái) và tái tạo (phải)

Gate nghiệm thu: người dùng duyệt bảng so sánh + PNG thì Task 6 mới hoàn tất.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = PROJECT_ROOT / "examples" / "MTI_1504202601_Thông_tin_về_các_bản_vá_lỗi_Patch_Tuesday_Microsoft.docx"
OUT_DIR = PROJECT_ROOT / "data" / "mti" / "reports" / "patch-tuesday" / "2026-Apr"
SUG_CACHE = PROJECT_ROOT / "data" / "mti" / "sug-cache"
TEMPLATE = PROJECT_ROOT / "templates" / "reports" / "patch_tuesday_template.docx"
MONTH_ID = "2026-Apr"

_RED = [255, 0, 0]        # chuẩn 04/2026 (FF0000)
_RED_ALTERNATE = [238, 0, 0]
_BLUE_INTRO = [68, 114, 196]  # chuẩn 04/2026: xanh Office 4472C4
_GOLD = [191, 144, 0]


def _paras(inspect: dict) -> list[dict]:
    return [b for b in inspect.get("blocks", []) if b.get("type") == "paragraph"]


def _first_run_color(block: dict) -> list[int] | None:
    runs = block.get("runs") or []
    for run in runs:
        color = (run.get("props") or {}).get("color") or {}
        rgb = color.get("Rgb")
        if rgb:
            return rgb
    return None


def _check(name: str, ok: bool, note: str = "", diffs: list | None = None, details: dict | None = None) -> None:
    if not ok and diffs is not None:
        diffs.append({"check": name, "note": note})


def compare_inspects(original: dict, reproduced: dict) -> dict:
    """So sánh hai wordcraft inspect JSON theo các chiều layout của khuôn báo cáo."""
    diffs: list[dict] = []
    details: dict[str, object] = {}

    o_paras, r_paras = _paras(original), _paras(reproduced)

    o_title = o_paras[0]["text"].strip() if o_paras else ""
    r_title = r_paras[0]["text"].strip() if r_paras else ""
    title_color_ok = _first_run_color(o_paras[0] if o_paras else {}) == _GOLD and _first_run_color(r_paras[0] if r_paras else {}) == _GOLD
    _check("title_text_and_gold_color", title_color_ok and o_title == r_title,
           f"gốc={o_title[:60]!r} vs tái tạo={r_title[:60]!r}", diffs)

    o_styles = {b.get("style") for b in o_paras}
    r_styles = {b.get("style") for b in r_paras}
    _check("style_usage_normal_and_list", o_styles <= {"Normal", "ListParagraph"} and r_styles <= {"Normal", "ListParagraph"},
           f"styles gốc={sorted(o_styles)} tái tạo={sorted(r_styles)}", diffs)

    o_texts = [b.get("text", "") for b in o_paras]
    r_texts = [b.get("text", "") for b in r_paras]
    _check("summary_heading", "Tóm tắt cảnh báo" in o_texts and "Tóm tắt cảnh báo" in r_texts, "thiếu heading Tóm tắt cảnh báo", diffs)
    _check("deep_dive_heading", "Mô tả về lỗ hổng" in o_texts and "Mô tả về lỗ hổng" in r_texts, "thiếu heading Mô tả về lỗ hổng", diffs)

    def _colored_paragraphs_color_texts(paras, color):
        return [b.get("text", "") for b in paras if _first_run_color(b) == color]

    _check("summary_intro_blue",
           bool(_colored_paragraphs_color_texts(o_paras, _BLUE_INTRO)) and bool(_colored_paragraphs_color_texts(r_paras, _BLUE_INTRO)),
           "thiếu câu dẫn nhập màu xanh (4472C4) trong một bản", diffs)

    o_links = [t for t in o_texts if "msrc.microsoft.com/update-guide" in t]
    r_links = [t for t in r_texts if "msrc.microsoft.com/update-guide" in t]
    _check("msrc_links_present", bool(o_links) and bool(r_links), "thiếu link MSRC trong một bản", diffs)

    alert_re = re.compile(r"Có \d+ lỗ hổng (được tiết lộ công khai|đã bị khai thác|được công bố đang được khai thác tích cực)")
    def _alert_kinds(paras):
        texts = _colored_paragraphs_color_texts(paras, _RED) + _colored_paragraphs_color_texts(paras, _RED_ALTERNATE)
        return {m.group(1) for t in texts for m in [alert_re.match(t.strip())] if m}

    o_alert_kinds, r_alert_kinds = _alert_kinds(o_paras), _alert_kinds(r_paras)
    _check("alert_red_sentences", bool(r_alert_kinds) and (o_alert_kinds or set()) <= r_alert_kinds,
           f"câu đỏ gốc={sorted(o_alert_kinds)} tái tạo={sorted(r_alert_kinds)}", diffs)

    breakdown = re.compile(r"^(\d+) lỗ hổng (.+)$", re.M)
    o_break = [m.group(2) for t in o_texts for m in [breakdown.match(t.strip())] if m]
    r_break = [m.group(2) for t in r_texts for m in [breakdown.match(t.strip())] if m]
    _check("breakdown_lines", o_break == r_break, f"phân bố gốc={o_break} tái tạo={r_break}", diffs)

    cve_head = re.compile(r"^(CVE-\d{4}-\d+):")
    o_cves = {m.group(1) for t in o_texts for m in [cve_head.match(t.strip())] if m}
    r_cves = {m.group(1) for t in r_texts for m in [cve_head.match(t.strip())] if m}
    _check("deep_dive_cve_headers", o_cves == r_cves, f"CVE gốc={sorted(o_cves)} tái tạo={sorted(r_cves)}", diffs)

    labels = ("Phân tích lỗ hổng:", "Điều kiện khai thác:", "Phiên bản bị ảnh hưởng",
              "Khuyến cáo thực hiện:", "Thông tin tham khảo:")
    missing = [l for l in labels if (l in o_texts) and (l not in r_texts)]
    _check("deep_dive_labels", not missing, f"bản gốc có label mà bản tái tạo thiếu: {missing}", diffs)

    table_intro = re.compile(r"^Danh sách tổng hợp \d+ lỗ hổng")
    _check("table_intro_red_line",
           any(table_intro.match(t.strip()) for t in o_texts) and any(table_intro.match(t.strip()) for t in r_texts),
           "thiếu dòng đỏ 'Danh sách tổng hợp ...' dẫn vào bảng", diffs)

    o_tables = [b for b in original.get("blocks", []) if b.get("type") == "table"]
    r_tables = [b for b in reproduced.get("blocks", []) if b.get("type") == "table"]
    o_rows = len(o_tables[0]["cells"]) - 1 if o_tables else 0
    r_rows = len(r_tables[0]["cells"]) - 1 if r_tables else 0
    details["table_rows"] = {"original": o_rows, "reproduced": r_rows}
    _check("table_header",
           bool(o_tables) == bool(r_tables) and (not o_tables or o_tables[0]["cells"][0] == r_tables[0]["cells"][0]),
           "header bảng khác nhau", diffs)

    checks_total = 12  # title, styles, 2 heading, intro, link, câu đỏ, breakdown, CVE, labels, dẫn-bảng, header-bảng
    passed = checks_total - len(diffs)
    return {"similarity": round(passed / checks_total, 4), "diffs": diffs, "details": details}


# --------------------------------------------------------------------------
# repro pipeline


def _wordcraft(*args: str) -> str:
    return subprocess.run(["wordcraft-cli", *args], check=True, capture_output=True, text=True).stdout


def _extract_blueprint(original_inspect: dict) -> dict:
    """Lấy report_code + danh sách CVE deep-dive + link từ bản gốc."""
    texts = [b.get("text", "") for b in _paras(original_inspect)]
    title = next((t for t in texts if "MTI-" in t), "")
    m = re.search(r"\[(MTI-[\d]+)\]", title)
    report_code = m.group(1) if m else "MTI-1504202601"
    deep_dive_ids = sorted({mm.group(1) for t in texts for mm in [re.match(r"^(CVE-\d{4}-\d+):", t.strip())] if mm})
    return {"report_code": report_code, "deep_dive_ids": deep_dive_ids, "title": title}


def _fetch_affected_products(month_id: str, cve_ids: list[str]) -> dict[str, list[str]]:
    import requests

    out: dict[str, list[str]] = {}
    for cve in cve_ids:
        url = (
            "https://api.msrc.microsoft.com/sug/v2.0/byMonth/affectedProduct"
            f"?$filter=releaseNumber eq '{month_id}' and cveNumber eq '{cve}'&$top=1000"
        )
        rows = []
        while url:
            resp = requests.get(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"}, timeout=120)
            resp.raise_for_status()
            payload = resp.json()
            rows.extend(payload.get("value") or [])
            url = payload.get("@odata.nextLink")
        out[cve] = sorted({str(r.get("baseProductName") or r.get("product") or "") for r in rows if (r.get("baseProductName") or r.get("product"))})
    return out


async def _draft_deep_dives(evidence, profile_id: str = "mti") -> list[dict]:
    from ui._lib.report_generator.ai_adapters import ApiDraftingAdapter

    adapter = ApiDraftingAdapter()
    return await adapter.draft_patch_tuesday(evidence, profile_id=profile_id)


def _render_side_by_side(original_pdf_pages: int, reproduced_pages: int, work_dir: Path) -> int:
    from PIL import Image

    pages = min(original_pdf_pages, reproduced_pages)
    for page in range(1, pages + 1):
        o_png = work_dir / f"orig_{page:03d}.png"
        r_png = work_dir / f"repr_{page:03d}.png"
        _wordcraft("render", str(ORIGINAL), str(o_png), "--page", str(page))
        _wordcraft("render", str(work_dir / "MTI_1504202601_reproduced.docx"), str(r_png), "--page", str(page))
        left, right = Image.open(o_png), Image.open(r_png)
        height = max(left.height, right.height)
        combined = Image.new("RGB", (left.width + right.width, height), "white")
        combined.paste(left, (0, 0))
        combined.paste(right, (left.width, 0))
        combined.save(work_dir / f"page_{page:03d}_side_by_side.png")
        o_png.unlink()
        r_png.unlink()
    return pages


def main() -> int:
    import asyncio
    import sys

    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))

    from ui._lib.report_generator.patch_tuesday import build_report_data, fetch_sug_vulnerabilities
    from ui._lib.report_generator.patch_tuesday_docx import render_patch_tuesday_report

    # .env của máy chứa credentials analyzer; nạp vào environ (không in ra)
    from mbi.local_runtime import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", __import__("os").environ)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("[1/7] inspect bản gốc 04/2026 ...")
    original_inspect = json.loads(_wordcraft("inspect", str(ORIGINAL)))
    blueprint = _extract_blueprint(original_inspect)
    print(f"      report_code={blueprint['report_code']} | deep-dive CVE={blueprint['deep_dive_ids']}")

    print("[2/7] fetch SUG 2026-Apr (cache) ...")
    rows = fetch_sug_vulnerabilities(MONTH_ID, cache_dir=SUG_CACHE)
    print(f"      {len(rows)} rows")

    print("[3/7] affected products cho deep-dive CVE ...")
    affected = _fetch_affected_products(MONTH_ID, blueprint["deep_dive_ids"])
    for cve, products in affected.items():
        print(f"      {cve}: {len(products)} sản phẩm")

    report = build_report_data(
        rows,
        month_id=MONTH_ID,
        report_code=blueprint["report_code"],
        deep_dive_ids=blueprint["deep_dive_ids"],
        affected_products=affected,
    )
    print(f"      cohort: {report.total_count} | disclosed: {report.disclosed} | exploited: {report.exploited}")

    print("[4/7] LLM biên tập deep-dive ...")
    deep_dives = asyncio.run(_draft_deep_dives(report.deep_dive_evidence))
    print(f"      {len(deep_dives)} deep-dive")

    print("[5/7] render docx tái tạo ...")
    out_docx = render_patch_tuesday_report(
        report, deep_dives, TEMPLATE, OUT_DIR / "MTI_1504202601_reproduced.docx"
    )

    print("[6/7] so sánh máy ...")
    reproduced_inspect = json.loads(_wordcraft("inspect", str(out_docx)))
    comparison = compare_inspects(original_inspect, reproduced_inspect)
    comparison["blueprint"] = blueprint
    (OUT_DIR / "comparison.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"      similarity: {comparison['similarity']}")
    for diff in comparison["diffs"]:
        print(f"      DIFF {diff['check']}: {diff['note']}")

    print("[7/7] render side-by-side PNG ...")
    pages = _render_side_by_side(original_inspect.get("pages", 1), reproduced_inspect.get("pages", 1), OUT_DIR)
    print(f"      {pages} trang")

    print(f"\nHoàn tất: {OUT_DIR}")
    print("Gate: người dùng duyệt comparison.json + các PNG side-by-side thì Task 6 mới complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
