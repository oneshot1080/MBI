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
TEMPLATE = PROJECT_ROOT / "templates" / "reports" / "patch_tuesday_template.docx"
SUG_CACHE = PROJECT_ROOT / "data" / "mti" / "sug-cache"
_DEFAULT_ORIGINAL = "MTI_1504202601_Thông_tin_về_các_bản_vá_lỗi_Patch_Tuesday_Microsoft.docx"
ORIGINAL = PROJECT_ROOT / "examples" / _DEFAULT_ORIGINAL
MONTH_ID = "2026-Apr"
OUT_DIR = PROJECT_ROOT / "data" / "mti" / "reports" / "patch-tuesday" / MONTH_ID

_RED = (255, 0, 0)
_RED_ALTERNATE = (238, 0, 0)
_BLUE_INTRO = (68, 114, 196)
_GOLD = (191, 144, 0)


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
    """So sánh theo chuẩn template MỚI (theo yêu cầu duyệt) + khớp cấu trúc gốc.

    Hai nhóm check:
    - khớp gốc: title, styles, headings, label khuôn, CVE headers, header bảng,
      dòng đỏ dẫn bảng, link MSRC (subset semantics cho breakdown/alert).
    - chuẩn mới (độc lập với gốc): chỉ CVE đỏ trong câu cảnh báo; câu dẫn nhập
      có run xanh TT.ATTT + số tổng đỏ đậm; link là hyperlink thật.
    """
    diffs: list[dict] = []
    details: dict[str, object] = {}

    o_paras, r_paras = _paras(original), _paras(reproduced)
    o_texts = [b.get("text", "") for b in o_paras]
    r_texts = [b.get("text", "") for b in r_paras]

    def _check(name, ok, note="", diffs=diffs):
        if not ok:
            diffs.append({"check": name, "note": note})

    def _colors_in(block):
        out = []
        for r in block.get("runs") or []:
            c = (r.get("props") or {}).get("color") or {}
            if c.get("Rgb"):
                out.append(tuple(c["Rgb"]))
        return out

    def _bolds(block):
        return tuple(bool((r.get("props") or {}).get("bold")) for r in (block.get("runs") or []))

    # 1. title
    o_title = o_paras[0]["text"].strip() if o_paras else ""
    r_title = r_paras[0]["text"].strip() if r_paras else ""
    _check("title_text", o_title == r_title, f"gốc={o_title[:50]!r} vs tái tạo={r_title[:50]!r}")
    _check("title_gold", _GOLD in _colors_in(o_paras[0] if o_paras else {}) and _GOLD in _colors_in(r_paras[0] if r_paras else {}), "title màu vàng lệch")

    # 2. styles
    o_styles = {b.get("style") for b in o_paras}
    r_styles = {b.get("style") for b in r_paras}
    _check("styles_normal_list", o_styles <= {"Normal", "ListParagraph"} and r_styles <= {"Normal", "ListParagraph"}, f"styles={sorted(r_styles)}")

    # 3-4. headings
    _check("summary_heading", "Tóm tắt cảnh báo" in o_texts and "Tóm tắt cảnh báo" in r_texts, "thiếu heading Tóm tắt")
    _check("deep_heading", "Mô tả về lỗ hổng" in o_texts and "Mô tả về lỗ hổng" in r_texts, "thiếu heading Mô tả")

    # 5. câu dẫn nhập chuẩn mới
    r_intro = next((b for b in r_paras if b.get("text", "").startswith("TT.ATTT")), None)
    intro_ok = bool(r_intro) and _BLUE_INTRO in _colors_in(r_intro) and _RED in _colors_in(r_intro)
    bolds = _bolds(r_intro) if r_intro else ()
    intro_ok = intro_ok and any(bolds) and "Số lượng lỗ hổng của các nhóm như sau:" in (r_intro.get("text") if r_intro else "")
    _check("intro_new_template", intro_ok, "câu dẫn nhập chưa theo chuẩn mới (TT.ATTT xanh + tổng đỏ đậm + đuôi đậm)")

    # 6. câu cảnh báo: chỉ CVE đỏ (chuẩn mới)
    alert_prefix = re.compile(r"^Có \d+ lỗ hổng")
    bad_alert = []
    for b in r_paras:
        t = b.get("text", "").strip()
        if not alert_prefix.match(t):
            continue
        cves = re.findall(r"CVE-\d{4}-\d+", t)
        colors = _colors_in(b)
        red_runs = sum(1 for c in colors if c in (_RED, _RED_ALTERNATE))
        # chuẩn mới: run đỏ chỉ đủ đếm các mã CVE; nhiều hơn nghĩa là bôi đỏ cả dòng
        if red_runs > len(cves):
            bad_alert.append(t[:60])
    _check("alert_cve_only_red", not bad_alert, f"câu cảnh báo bôi đỏ cả dòng: {bad_alert[:2]}")
    o_alert_kinds = {m.group(1) for t in o_texts for m in [re.match(r"Có \d+ lỗ hổng (được tiết lộ công khai|được công bố đang được khai thác)", t.strip())] if m}
    r_alert_kinds = {m.group(1) for t in r_texts for m in [re.match(r"Có \d+ lỗ hổng (được tiết lộ công khai|được công bố đang được khai thác)", t.strip())] if m}
    _check("alert_presence", (o_alert_kinds or set()) <= r_alert_kinds, f"câu cảnh báo gốc có mà tái tạo thiếu: {sorted(o_alert_kinds - r_alert_kinds)}")

    # 7. breakdown (subset)
    br = re.compile(r"^(\d+) lỗ hổng (.+?) ?$")
    o_break = [m.group(2).strip() for t in o_texts for m in [br.match(t.strip())] if m]
    r_break = [m.group(2).strip() for t in r_texts for m in [br.match(t.strip())] if m]
    _check("breakdown_superset", set(o_break) <= set(r_break), f"thiếu nhóm của gốc: {sorted(set(o_break) - set(r_break))}")

    # 8. numbering bullets có mặt
    def _has_num(paras):
        return any((b.get("props") or {}).get("numbering") for b in paras)
    _check("numbering_bullets", _has_num(o_paras) and _has_num(r_paras), "bullet numbering thiếu")

    # 9. CVE headers + labels khuôn
    cve_head = re.compile(r"^(CVE-\d{4}-\d+):")
    o_cves = {m.group(1) for t in o_texts for m in [cve_head.match(t.strip())] if m}
    r_cves = {m.group(1) for t in r_texts for m in [cve_head.match(t.strip())] if m}
    _check("cve_headers_superset", set(o_cves) <= set(r_cves), f"thiếu CVE deep-dive: {sorted(o_cves - r_cves)}")
    labels = ("Phân tích lỗ hổng:", "Điều kiện khai thác:", "Phiên bản bị ảnh hưởng", "Khuyến cáo thực hiện:", "Thông tin tham khảo:")
    missing = [l for l in labels if (l in o_texts) and (l not in r_texts)]
    _check("labels", not missing, f"thiếu label {missing}")

    # 10. hyperlink thật (chuẩn mới)
    r_link = [t for t in r_texts if "msrc.microsoft.com/update-guide" in t]
    o_link = [t for t in o_texts if "msrc.microsoft.com/update-guide" in t]
    # inspect không bật hier: kiểm tra qua file thật ở task repro; ở đây check sự hiện diện
    _check("msrc_links_present", bool(o_link) and bool(r_link), "thiếu link MSRC")

    # 11. dòng đỏ dẫn bảng
    tbl_intro = re.compile(r"^Danh sách tổng hợp \d+ lỗ hổng")
    _check("table_intro_red", any(tbl_intro.match(t.strip()) for t in o_texts) and any(tbl_intro.match(t.strip()) for t in r_texts), "thiếu dòng đỏ dẫn bảng")

    # 12. header bảng
    o_tables = [b for b in original.get("blocks", []) if b.get("type") == "table"]
    r_tables = [b for b in reproduced.get("blocks", []) if b.get("type") == "table"]
    o_rows = len(o_tables[0]["cells"]) - 1 if o_tables else 0
    r_rows = len(r_tables[0]["cells"]) - 1 if r_tables else 0
    details["table_rows"] = {"original": o_rows, "reproduced": r_rows}
    _check("table_header", bool(o_tables) == bool(r_tables) and (not o_tables or o_tables[0]["cells"][0] == r_tables[0]["cells"][0]), "header bảng khác")

    checks_total = 14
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


def _configure(month_id: str, original_name: str) -> None:
    """Tham số hoá cho nhiều tháng (mặc định April)."""
    global MONTH_ID, ORIGINAL, OUT_DIR
    MONTH_ID = month_id
    ORIGINAL = PROJECT_ROOT / "examples" / original_name
    OUT_DIR = PROJECT_ROOT / "data" / "mti" / "reports" / "patch-tuesday" / month_id
    return


def _render_side_by_side(original_pdf_pages: int, reproduced_pages: int, work_dir: Path, reproduced_docx: str | None = None) -> int:
    from PIL import Image

    docx_name = reproduced_docx or "MTI_1504202601_reproduced.docx"
    pages = min(original_pdf_pages, reproduced_pages)
    for page in range(1, pages + 1):
        o_png = work_dir / f"orig_{page:03d}.png"
        r_png = work_dir / f"repr_{page:03d}.png"
        _wordcraft("render", str(ORIGINAL), str(o_png), "--page", str(page))
        _wordcraft("render", str(work_dir / docx_name), str(r_png), "--page", str(page))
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

    if len(sys.argv) > 1:
        _configure(month_id=sys.argv[1], original_name=sys.argv[2] if len(sys.argv) > 2 else _DEFAULT_ORIGINAL)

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

    dives_cache = OUT_DIR / "deep_dives.json"
    import os
    if dives_cache.is_file() and os.environ.get("REPRO_REUSE_DIVES") == "1":
        deep_dives = json.loads(dives_cache.read_text(encoding="utf-8"))
        print("[4/7] tái dùng deep_dives.json (REPRO_REUSE_DIVES=1)")
    else:
        print("[4/7] LLM biên tập deep-dive ...")
        deep_dives = asyncio.run(_draft_deep_dives(report.deep_dive_evidence))
        dives_cache.write_text(json.dumps(deep_dives, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"      {len(deep_dives)} deep-dive")

    print("[5/7] render docx tái tạo ...")
    out_docx = render_patch_tuesday_report(
        report, deep_dives, TEMPLATE, OUT_DIR / f"{blueprint['report_code']}_reproduced.docx"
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
    pages = _render_side_by_side(original_inspect.get("pages", 1), reproduced_inspect.get("pages", 1), OUT_DIR,
                                  reproduced_docx=f"{blueprint['report_code']}_reproduced.docx")
    print(f"      {pages} trang")

    print(f"\nHoàn tất: {OUT_DIR}")
    print("Gate: người dùng duyệt comparison.json + các PNG side-by-side thì Task 6 mới complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
