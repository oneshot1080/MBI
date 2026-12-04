"""Gold-labeling orchestration for the x-mti-news 3,000-item dataset.

Deterministic bookkeeping around the (non-deterministic) labeling agents:

- `status`      : report per-batch validity, pending batches, missing ids.
- `prepare`     : render self-contained prompt files for pending batches.
- `ingest`      : validate + normalize raw agent output into `batches/batch_NNN.json`.
- `merge`       : write `merged_valid.json` (+ `unresolved_errors.json`).
- `qa-sample`   : stratified 60-item QA audit sample + 2 reviewer prompts.
- `qa-collect`  : merge reviewer outputs into `qa_audit.json`.

The validation rules mirror `mbi/adapters/analysis/sparse_codec.py` (4-rule v2,
no hallucinated CVE, no vendor-bulletin on a single CVE) so the dataset cannot
drift from the serving-time contract.

Usage:
    python tools/local_finetune/x_gold_label.py status
    python tools/local_finetune/x_gold_label.py prepare --batch 26 --batch 40
    python tools/local_finetune/x_gold_label.py ingest --batch 40
    python tools/local_finetune/x_gold_label.py merge
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

MBI_ROOT = Path("/home/nguyenluu/Desktop/MBI")
WORK_DIR = MBI_ROOT / "data/x-mti-news/work/gold_labeling"
BATCH_DIR = WORK_DIR / "batches"
RAW_DIR = WORK_DIR / "raw"
PROMPT_DIR = WORK_DIR / "prompts"
INPUT_PATH = WORK_DIR / "input_3000.json"
SYSTEM_PROMPT_PATH = WORK_DIR / "system_prompt.txt"

BATCH_SIZE = 50
QA_TOTAL = 60

VALID_RULES = ("vulnerability", "malware", "cyber-intrusion", "vendor-bulletin")
VALID_RULE_SET = set(VALID_RULES)
VALID_TAGS = (
    "rce",
    "lpe",
    "auth-bypass",
    "zero-day",
    "kev",
    "supply-chain",
    "banking",
    "vietnam",
    "asia-sea",
    "android",
    "patch-tuesday",
)
VALID_TAG_SET = set(VALID_TAGS)
CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)
# Sources occasionally use non-ASCII hyphen look-alikes inside CVE ids
# (`CVE‑2026‑132165`); canonicalize them so the CVE anchor is not silently lost.
_DASH_VARIANTS = dict.fromkeys(
    (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212, 0xFE63, 0xFF0D), "-"
)


def canonicalize_cve_text(text: str) -> str:
    return text.translate(_DASH_VARIANTS)


# --------------------------------------------------------------------------- io
def load_input() -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(INPUT_PATH.read_text(encoding="utf-8"))
    return data


def load_system_prompt() -> str:
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")


def make_batches(items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    return [items[i : i + BATCH_SIZE] for i in range(0, len(items), BATCH_SIZE)]


def batch_path(idx: int) -> Path:
    return BATCH_DIR / f"batch_{idx:03d}.json"


def read_batch(idx: int) -> dict[str, Any]:
    path = batch_path(idx)
    if not path.is_file():
        return {}
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data


def write_batch(idx: int, labels: dict[int, dict[str, Any]]) -> None:
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    payload = {str(mid): labels[mid] for mid in sorted(labels)}
    batch_path(idx).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


# ------------------------------------------------------------------ validation
def _clean_list(raw: Any, *, lowercase: bool = False) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for val in raw:
        text = str(val).strip()
        if lowercase:
            text = text.casefold()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _check_cve_discipline(
    entry: dict[str, Any], src_item: dict[str, Any], rules: list[str]
) -> tuple[list[str], list[str]]:
    """Return (errors, canonical CVE list) — labels may not invent or drop source CVEs."""
    src_cves = {c.upper() for c in CVE_RE.findall(canonicalize_cve_text(src_item["clean_text"]))}
    cleaned_c = [
        x.upper() if x.lower().startswith("cve-") else x for x in _clean_list(entry.get("c"))
    ]
    out_cves = {x.upper() for x in cleaned_c if CVE_RE.fullmatch(x)}

    errors: list[str] = []
    hallucinated = out_cves - src_cves
    if hallucinated:
        errors.append(f"hallucinated CVEs not in source text: {sorted(hallucinated)}")
    if "vulnerability" in rules and src_cves and not src_cves.issubset(out_cves):
        errors.append(
            f"vulnerability rule missing explicit source CVEs: {sorted(src_cves - out_cves)}"
        )
    return errors, cleaned_c


def _check_rule_requirements(entry: dict[str, Any], rules: list[str], summary: str) -> list[str]:
    errors: list[str] = []
    if not rules:
        errors.append("d=='M' requires at least 1 valid rule in r")
    if len(summary) < 15:
        errors.append("d=='M' requires a complete Vietnamese summary in s (>= 15 chars)")
    rc = str(entry.get("rc") or "").strip()
    adv = str(entry.get("adv") or "").strip()
    if "vendor-bulletin" in rules and not rc and not adv:
        errors.append(
            "vendor-bulletin requires explicit adv or rc (single CVEs must not use vendor-bulletin)"
        )
    return errors


def normalize_and_validate(
    entry: Any, src_item: dict[str, Any]
) -> tuple[dict[str, Any] | None, list[str]]:
    """Return (normalized_label_or_None, list_of_errors)."""
    if not isinstance(entry, dict):
        return None, ["entry is not a JSON object"]
    try:
        mid = int(str(entry.get("id")))
    except (TypeError, ValueError):
        return None, ["invalid integer id"]

    if mid != int(src_item["synthetic_obs_id"]):
        return None, [f"id mismatch {mid} != {src_item['synthetic_obs_id']}"]

    disp = str(entry.get("d", "")).strip().upper()
    if disp not in ("M", "E"):
        return None, [f"invalid d={disp!r}; expected M or E"]
    if disp == "E":
        return {"id": mid, "d": "E"}, []

    rules = [r for r in _clean_list(entry.get("r")) if r in VALID_RULE_SET]
    summary = str(entry.get("s") or "").strip()

    errors = _check_rule_requirements(entry, rules, summary)
    cve_errors, cleaned_c = _check_cve_discipline(entry, src_item, rules)
    errors.extend(cve_errors)

    tags = [t for t in _clean_list(entry.get("g"), lowercase=True) if t in VALID_TAG_SET]
    p = _clean_list(entry.get("p"))
    m = _clean_list(entry.get("m"))
    t = _clean_list(entry.get("t"))
    v = _clean_list(entry.get("v"))
    rc = str(entry.get("rc") or "").strip()
    adv = str(entry.get("adv") or "").strip()

    if errors:
        return None, errors

    norm: dict[str, Any] = {"id": mid, "d": "M", "r": rules, "s": summary}
    for key, value in (
        ("g", tags),
        ("c", cleaned_c),
        ("p", p),
        ("m", m),
        ("t", t),
        ("v", v),
        ("rc", rc),
        ("adv", adv),
    ):
        if value:
            norm[key] = value
    return norm, []


def scan_batches(
    items: list[dict[str, Any]],
) -> tuple[dict[int, dict[str, Any]], dict[int, list[int]], dict[int, dict[int, str]]]:
    """Return (valid_labels, pending_batches -> missing ids, errors_by_batch)."""
    valid: dict[int, dict[str, Any]] = {}
    pending: dict[int, list[int]] = {}
    errors: dict[int, dict[int, str]] = {}
    for b_idx, batch in enumerate(make_batches(items)):
        saved = read_batch(b_idx)
        missing: list[int] = []
        batch_errors: dict[int, str] = {}
        for it in batch:
            sid = str(it["synthetic_obs_id"])
            mid = int(it["synthetic_obs_id"])
            if sid not in saved:
                missing.append(mid)
                continue
            norm, errs = normalize_and_validate(saved[sid], it)
            if norm is None:
                missing.append(mid)
                batch_errors[mid] = "; ".join(errs)
            else:
                valid[mid] = norm
        if missing:
            pending[b_idx] = missing
        if batch_errors:
            errors[b_idx] = batch_errors
    return valid, pending, errors


# --------------------------------------------------------------------- prompts
def build_prompt(
    system_prompt: str,
    items: list[dict[str, Any]],
    repair_notes: dict[int, str] | None = None,
) -> str:
    header = (
        f"{system_prompt}\n\n"
        "[HƯỚNG DẪN BỔ SUNG CHO DỮ LIỆU KÊNH X-MTI-NEWS ĐÃ TIỀN XỬ LÝ]\n"
        "Mỗi mục bên dưới là 1 bài tin đơn đã tách sạch (từ 1 bài X/Twitter).\n"
        "Hãy gán nhãn ĐẦY ĐỦ CHO TẤT CẢ CÁC ID ĐẦU VÀO và trả về tool `finish` theo "
        'schema `{"items": [...]}`.\n'
        "Quy tắc chất lượng bắt buộc:\n"
        '1. Phân loại "E" (chỉ trả về {"id": ..., "d": "E"}) cho:\n'
        "   - Single-IOC phishing/domain đơn lẻ (chỉ liệt kê 1 URL/IP phishing mà không nêu "
        "họ mã độc mới hay sự cố xâm nhập tổ chức cụ thể);\n"
        "   - Tin quảng bá sản phẩm/hội thảo/mẹo bảo mật chung (vd quảng cáo tool Vault Radar, "
        "cảnh báo BEC chung chung không có vụ việc cụ thể);\n"
        "   - Tin ransomware leak-site/darkweb chỉ là tuyên bố đơn phương chưa xác nhận VÀ "
        "không có phân tích kỹ thuật mã độc (trừ khi nạn nhân là tổ chức trọng yếu/tài chính "
        "hoặc rò rỉ đã có bằng chứng xác thực);\n"
        "   - CVE vặt mức thấp / thiết bị gia dụng ít tác động hoặc write-up CVE cũ (2021-2024) "
        "không có khai thác mới.\n"
        '2. Phân loại "M":\n'
        "   - `r`: Chọn 1 rule cốt lõi nhất (chỉ chọn 2 nếu thực sự vừa là vulnerability vừa có "
        "malware cụ thể). `vendor-bulletin` CHỈ dùng khi có `adv` tường minh hoặc `rc` đợt vá "
        "nhiều lỗ hổng — TUYỆT ĐỐI KHÔNG gán cho CVE đơn lẻ.\n"
        "   - `c`: CHỈ lấy mã `CVE-...` / `GHSA-...` xuất hiện nguyên văn trong tin. Nếu gán "
        "`vulnerability` và tin có `CVE-...`, PHẢI trích đủ vào `c`.\n"
        "   - `p`: Định dạng `<Vendor>; <Product>` (vd `Apple; iOS`, `Docker; Docker Engine`, "
        "`TYPO3; TYPO3 CMS`).\n"
        "   - `m`: Tên họ mã độc/stealer/RAT/ransomware; `t`: Tên nhóm tấn công/APT (không nhầm "
        "với malware hay nạn nhân); `v`: Tên tổ chức nạn nhân.\n"
        "   - `g`: Chỉ dùng trong tập tag cho phép khi có bằng chứng trực tiếp.\n"
        "   - `s`: Đúng 1-2 câu tiếng Việt súc tích, đủ chủ-vị, nêu rõ sự cố/lỗ hổng/mã độc và "
        "tác động; bỏ câu khuyên nhủ chung chung.\n\n"
    )
    lines: list[str] = []
    for it in items:
        mid = it["synthetic_obs_id"]
        note = f" [FIX ERROR: {repair_notes[mid]}]" if repair_notes and mid in repair_notes else ""
        cves = it.get("extracted_cves") or []
        cves_hint = f" (cves={','.join(cves)})" if cves else ""
        lines.append(f"[id={mid} tier={it['source_tier']}{cves_hint}]{note}\n{it['clean_text']}")
    return header + "[DANH SÁCH CÁC MỤC CẦN GÁN NHÃN]\n\n" + "\n\n---\n\n".join(lines)


# ------------------------------------------------------------------- commands
def cmd_status(_args: argparse.Namespace) -> int:
    items = load_input()
    valid, pending, errors = scan_batches(items)
    counts = Counter("M" if v["d"] == "M" else "E" for v in valid.values())
    rules = Counter(r for v in valid.values() for r in (v.get("r") or []))
    print(
        json.dumps(
            {
                "input_items": len(items),
                "valid_labels": len(valid),
                "coverage_pct": round(100.0 * len(valid) / len(items), 1),
                "disposition": dict(counts),
                "rules": dict(rules),
                "pending_batches": {f"{b:03d}": len(m) for b, m in pending.items()},
                "pending_items": sum(len(m) for m in pending.values()),
                "batches_with_errors": {f"{b:03d}": len(e) for b, e in errors.items()},
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    items = load_input()
    by_id = {int(it["synthetic_obs_id"]): it for it in items}
    system_prompt = load_system_prompt()
    valid, pending, errors = scan_batches(items)
    targets = args.batch or sorted(pending) + [b for b in sorted(errors) if b not in pending]
    targets = sorted(set(targets))
    PROMPT_DIR.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {}
    for b_idx in targets:
        missing = pending.get(b_idx) or sorted(errors.get(b_idx, {}))
        if not missing:
            print(f"batch {b_idx:03d}: nothing to do", file=sys.stderr)
            continue
        notes = errors.get(b_idx, {})
        prompt = build_prompt(system_prompt, [by_id[mid] for mid in missing], notes)
        out = PROMPT_DIR / f"batch_{b_idx:03d}.txt"
        out.write_text(prompt, encoding="utf-8")
        manifest[f"{b_idx:03d}"] = {"ids": missing, "prompt": str(out), "chars": len(prompt)}
        print(f"batch {b_idx:03d}: {len(missing)} ids -> {out}", file=sys.stderr)
    print(json.dumps({"prepared": manifest, "valid_now": len(valid)}, ensure_ascii=False, indent=2))
    return 0


def _load_raw(path: Path) -> list[Any]:
    data: Any = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        entries: list[Any] = data
        return entries
    if isinstance(data, dict):
        if isinstance(data.get("items"), list):
            items: list[Any] = data["items"]
            return items
        return list(data.values())
    raise SystemExit(f"unsupported raw payload shape in {path}")


def cmd_ingest(args: argparse.Namespace) -> int:
    items = load_input()
    batches = make_batches(items)
    if not 0 <= args.batch < len(batches):
        raise SystemExit(f"batch index out of range 0..{len(batches) - 1}")
    batch = batches[args.batch]
    by_id = {int(it["synthetic_obs_id"]): it for it in batch}

    raw_path = Path(args.raw) if args.raw else RAW_DIR / f"batch_{args.batch:03d}.json"
    if not raw_path.is_file():
        raise SystemExit(f"raw file not found: {raw_path}")
    entries = _load_raw(raw_path)

    labels: dict[int, dict[str, Any]] = {}
    existing = read_batch(args.batch)
    for it in batch:
        sid = str(it["synthetic_obs_id"])
        if sid in existing:
            norm, _errs = normalize_and_validate(existing[sid], it)
            if norm is not None:
                labels[int(sid)] = norm

    errs_by_id: dict[int, list[str]] = {}
    seen: set[int] = set()
    for entry in entries:
        try:
            mid = int(entry.get("id"))
        except (AttributeError, TypeError, ValueError):
            continue
        seen.add(mid)
        if mid not in by_id:
            continue
        norm, errs = normalize_and_validate(entry, by_id[mid])
        if norm is not None:
            labels[mid] = norm
            errs_by_id.pop(mid, None)
        else:
            errs_by_id[mid] = errs

    write_batch(args.batch, labels)
    still_missing = sorted(mid for mid in by_id if mid not in labels)
    report = {
        "batch": args.batch,
        "raw_entries": len(entries),
        "valid_in_batch": sum(1 for mid in by_id if mid in labels),
        "batch_size": len(by_id),
        "invalid": {str(k): v for k, v in errs_by_id.items()},
        "missing": still_missing,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not report["invalid"] and not still_missing else 1


def cmd_merge(_args: argparse.Namespace) -> int:
    items = load_input()
    valid, pending, errors = scan_batches(items)
    merged = {str(mid): valid[mid] for mid in sorted(valid)}
    (WORK_DIR / "merged_valid.json").write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    unresolved = {str(b): {str(k): v for k, v in errs.items()} for b, errs in errors.items()}
    if unresolved:
        (WORK_DIR / "unresolved_errors.json").write_text(
            json.dumps(unresolved, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    elif (WORK_DIR / "unresolved_errors.json").is_file():
        (WORK_DIR / "unresolved_errors.json").unlink()
    counts = Counter("M" if v["d"] == "M" else "E" for v in valid.values())
    print(
        json.dumps(
            {
                "merged_valid": len(merged),
                "input_items": len(items),
                "disposition": dict(counts),
                "pending_batches": {f"{b:03d}": len(m) for b, m in pending.items()},
                "unresolved": sum(len(e) for e in errors.values()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if len(merged) == len(items) else 1


QA_HEADER = (
    "Bạn là QA Auditor độc lập. Hãy kiểm tra từng cặp SOURCE + LABEL bên dưới.\n"
    "- `pass`: phân loại M/E, rule chính `r`, thực thể (`c`, `p`, `m`, `t`, `v`) và tóm tắt `s` "
    "đều chính xác.\n"
    "- `minor`: disposition & rule chính đúng, chỉ có tiểu tiết nhỏ (thiếu tag phụ, hơi dài/thiếu "
    "victim phụ).\n"
    "- `error`: sai disposition M/E, sai rule chính, bịa thực thể/CVE, hoặc nhầm actors/malware "
    "nghiêm trọng.\n"
    'Trả về qua `finish` cho TẤT CẢ các ID, schema `{"reviews": [{"id", "verdict", "note"}]}`.'
)


def cmd_qa_sample(_args: argparse.Namespace) -> int:
    items = load_input()
    valid, _pending, _errors = scan_batches(items)
    by_id = {int(it["synthetic_obs_id"]): it for it in items}
    system_prompt = load_system_prompt()

    buckets: dict[str, list[int]] = {
        "vulnerability": [],
        "malware": [],
        "cyber-intrusion": [],
        "vendor-bulletin": [],
        "E": [],
    }
    for mid, lbl in valid.items():
        if lbl["d"] == "E":
            buckets["E"].append(mid)
        else:
            buckets.setdefault(lbl["r"][0], []).append(mid)

    rng = random.Random(42)
    qa_ids: list[int] = []
    for bucket, target in (
        ("vulnerability", 15),
        ("malware", 15),
        ("cyber-intrusion", 15),
        ("vendor-bulletin", 5),
    ):
        pool = list(buckets.get(bucket, []))
        rng.shuffle(pool)
        qa_ids.extend(pool[:target])
    pool_e = list(buckets["E"])
    rng.shuffle(pool_e)
    qa_ids.extend(pool_e[: max(0, QA_TOTAL - len(qa_ids))])
    if len(qa_ids) < QA_TOTAL:
        used = set(qa_ids)
        extra = [mid for mid in valid if mid not in used]
        rng.shuffle(extra)
        qa_ids.extend(extra[: QA_TOTAL - len(qa_ids)])

    chunks = [sorted(qa_ids[: len(qa_ids) // 2]), sorted(qa_ids[len(qa_ids) // 2 :])]
    PROMPT_DIR.mkdir(parents=True, exist_ok=True)
    for i, chunk in enumerate(chunks, start=1):
        blocks = [
            f"[id={mid}]\nSOURCE: {by_id[mid]['clean_text']}\n"
            f"LABEL: {json.dumps(valid[mid], ensure_ascii=False)}"
            for mid in chunk
        ]
        (PROMPT_DIR / f"qa_{i}.txt").write_text(
            f"{system_prompt}\n\n{QA_HEADER}\n\n" + "\n\n---\n\n".join(blocks), encoding="utf-8"
        )
    print(json.dumps({"sampled": len(qa_ids), "chunks": chunks}, ensure_ascii=False, indent=2))
    return 0


def cmd_qa_collect(args: argparse.Namespace) -> int:
    reviews: list[dict[str, Any]] = []
    for raw in args.raw:
        data = json.loads(Path(raw).read_text(encoding="utf-8"))
        entries = data.get("reviews") if isinstance(data, dict) else data
        for entry in entries or []:
            try:
                mid = int(entry.get("id"))
            except (AttributeError, TypeError, ValueError):
                continue
            verdict = str(entry.get("verdict", "")).strip().lower()
            if verdict not in ("pass", "minor", "error"):
                verdict = "error"
            reviews.append(
                {"id": mid, "verdict": verdict, "note": str(entry.get("note", "")).strip()}
            )
    counts = Counter(r["verdict"] for r in reviews)
    payload = {
        "verdict_counts": dict(counts),
        "reviewed": len(reviews),
        "reviews": sorted(reviews, key=lambda r: r["id"]),
    }
    (WORK_DIR / "qa_audit.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps({"reviewed": len(reviews), "verdict_counts": dict(counts)}, ensure_ascii=False)
    )
    return 0


def cmd_apply_fixes(args: argparse.Namespace) -> int:
    """Overwrite existing labels from a reviewed fix file (`{id: label}`)."""
    items = load_input()
    batches = make_batches(items)
    by_id = {int(it["synthetic_obs_id"]): it for it in items}
    fixes = json.loads(Path(args.file).read_text(encoding="utf-8"))

    normalized: dict[int, dict[str, Any]] = {}
    failures: dict[str, list[str]] = {}
    for key, entry in fixes.items():
        mid = int(key)
        src = by_id.get(mid)
        if src is None:
            failures[key] = ["id not present in input_3000.json"]
            continue
        norm, errs = normalize_and_validate(entry, src)
        if norm is None:
            failures[key] = errs
            continue
        normalized[mid] = norm

    touched = sorted(
        b_idx
        for b_idx, batch in enumerate(batches)
        if any(int(it["synthetic_obs_id"]) in normalized for it in batch)
    )
    for b_idx in touched:
        batch = batches[b_idx]
        labels: dict[int, dict[str, Any]] = {}
        existing = read_batch(b_idx)
        for it in batch:
            sid = str(it["synthetic_obs_id"])
            if sid in existing:
                norm, _errs = normalize_and_validate(existing[sid], it)
                if norm is not None:
                    labels[int(sid)] = norm
        for it in batch:
            mid = int(it["synthetic_obs_id"])
            if mid in normalized:
                labels[mid] = normalized[mid]
        write_batch(b_idx, labels)

    print(
        json.dumps(
            {"applied": sorted(normalized), "batches": touched, "failures": failures},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if not failures else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="report labeling progress").set_defaults(func=cmd_status)

    p_prepare = sub.add_parser("prepare", help="render prompt files")
    p_prepare.add_argument("--batch", type=int, action="append", default=None)
    p_prepare.set_defaults(func=cmd_prepare)

    p_ingest = sub.add_parser("ingest", help="validate raw labels into a batch file")
    p_ingest.add_argument("--batch", type=int, required=True)
    p_ingest.add_argument("--raw", default=None, help="default: raw/batch_NNN.json")
    p_ingest.set_defaults(func=cmd_ingest)

    p_fix = sub.add_parser("apply-fixes", help="overwrite labels from a reviewed fix file")
    p_fix.add_argument("--file", required=True)
    p_fix.set_defaults(func=cmd_apply_fixes)

    sub.add_parser("merge", help="write merged_valid.json").set_defaults(func=cmd_merge)

    sub.add_parser("qa-sample", help="build QA audit sample").set_defaults(func=cmd_qa_sample)

    p_qa = sub.add_parser("qa-collect", help="merge reviewer outputs")
    p_qa.add_argument("--raw", action="append", required=True)
    p_qa.set_defaults(func=cmd_qa_collect)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
