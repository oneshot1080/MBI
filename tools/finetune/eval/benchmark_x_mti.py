#!/usr/bin/env python3
"""Build one comparable benchmark table from several ``eval_local_ft`` runs.

Every run is scored against the *same* gold test split, so the numbers are
apples-to-apples even after the gold labels are corrected:

    # reports produced by eval_local_ft.py (latency/throughput measured live)
    python tools/finetune/eval/benchmark_x_mti.py \
        --run mti_baseline=data/x-mti-news/work/gold_labeling/eval_baseline_mti_model.json \
        --run xmti_v1=data/x-mti-news/work/gold_labeling/eval_xmti_v1.json \
        --run xmti_v2=data/x-mti-news/work/gold_labeling/eval_xmti_v2.json

    # re-score saved responses against the *current* test.jsonl (no GPU needed)
    python tools/finetune/eval/benchmark_x_mti.py \
        --run xmti_v1=data/x-mti-news/work/gold_labeling/responses_xmti_v1.jsonl \
        --run xmti_v2=data/x-mti-news/work/gold_labeling/responses_xmti_v2.jsonl

Writes ``benchmark_<timestamp>.json`` plus a markdown table next to the first
run's directory (or ``--out-dir``).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

MBI_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import eval_local_ft as ev  # noqa: E402

DEFAULT_OUT_DIR = MBI_ROOT / "data/x-mti-news/work/gold_labeling"

# (key, label, higher_is_better, format)
ROWS: tuple[tuple[str, str, bool, str], ...] = (
    ("schema_valid_rate", "schema_valid", True, ".4f"),
    ("disp_f1", "disp_f1 (macro)", True, ".4f"),
    ("disp_accuracy", "disp_accuracy", True, ".4f"),
    ("rule_acc", "rule_acc", True, ".4f"),
    ("cve_recall", "cve_recall", True, ".4f"),
    ("cve_precision", "cve_precision", True, ".4f"),
    ("vuln_source_cve_recall", "vuln_source_cve_recall", True, ".4f"),
    ("entity_grounded_rate", "entity_grounded_rate", True, ".4f"),
    ("cve_hallucinated", "cve_hallucinated", False, "d"),
    ("entity_hallucinated", "entity_hallucinated", False, "d"),
    ("summary_ok_rate", "summary_ok_rate", True, ".4f"),
    ("msgs_per_min", "throughput (msg/phút)", True, ".1f"),
    ("latency_ms_p50", "latency p50 (ms)", False, ".0f"),
    ("latency_ms_p95", "latency p95 (ms)", False, ".0f"),
    ("completion_tokens", "completion_tokens", False, "d"),
    ("samples", "samples", True, "d"),
)


def _parse_runs(raw: Sequence[str]) -> list[tuple[str, Path]]:
    runs: list[tuple[str, Path]] = []
    for item in raw:
        name, sep, path = item.partition("=")
        if not sep or not name or not path:
            raise SystemExit(f"--run expects NAME=PATH, got {item!r}")
        runs.append((name, Path(path)))
    return runs


def _score_responses(path: Path, test_file: Path) -> dict[str, Any]:
    samples = ev.load_samples(test_file, None)
    saved = ev._load_responses(path)  # noqa: SLF001 - same-package helper
    scores = []
    for sample in samples:
        raw = saved.get(sample.message_id, "")
        score = ev.score_response(sample, raw)
        if not score.schema_valid and not score.schema_error:
            score.schema_error = "missing saved response"
        scores.append(score)
    metrics: dict[str, Any] = ev.aggregate(samples, scores, 0.0)
    return metrics


def _load_metrics(name: str, path: Path, test_file: Path) -> dict[str, Any]:
    if not path.exists():
        raise SystemExit(f"run {name!r}: file not found: {path}")
    if path.suffix == ".jsonl":
        scored: dict[str, Any] = _score_responses(path, test_file)
        return scored
    payload = json.loads(path.read_text(encoding="utf-8"))
    recorded = payload.get("test_file")
    if recorded and Path(recorded).name != test_file.name:
        print(
            f"warning: run {name!r} was scored on {recorded}, not {test_file}",
            file=sys.stderr,
        )
    return dict(payload.get("metrics") or {})


def _fmt(value: Any, spec: str) -> str:
    if value is None:
        return "-"
    if spec == "d":
        return str(int(value))
    try:
        return format(float(value), spec)
    except (TypeError, ValueError):
        return str(value)


def _markdown(results: list[tuple[str, dict[str, Any]]], baseline: str) -> str:
    names = [name for name, _ in results]
    lookup = dict(results)
    lines = [
        "| Metric | " + " | ".join(names) + f" | Δ {names[-1]} vs {baseline} |",
        "|---|" + "---|" * len(names) + "---|",
    ]
    for key, label, higher, spec in ROWS:
        cells = [_fmt(m.get(key), spec) for _, m in results]
        base = lookup[baseline].get(key)
        last = lookup[names[-1]].get(key)
        delta = "-"
        if isinstance(base, (int, float)) and isinstance(last, (int, float)) and base != last:
            diff = float(last) - float(base)
            good = diff > 0 if higher else diff < 0
            sign = "+" if diff > 0 else ""
            delta = f"{sign}{_fmt(diff, spec)} {'✅' if good else '⚠️'}"
        lines.append(f"| {label} | " + " | ".join(cells) + f" | {delta} |")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", required=True, metavar="NAME=PATH")
    parser.add_argument("--test-file", type=Path, default=ev.DEFAULT_TEST_FILE)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--baseline", default=None, help="run name used as the delta base")
    parser.add_argument("--no-markdown", action="store_true")
    args = parser.parse_args(argv)

    runs = _parse_runs(args.run)
    results = [(name, _load_metrics(name, path, args.test_file)) for name, path in runs]
    baseline = args.baseline or results[0][0]
    if baseline not in dict(results):
        raise SystemExit(f"unknown baseline {baseline!r}; choose one of {[n for n, _ in results]}")

    stamp = ev.time.strftime("%Y%m%dT%H%M%SZ", ev.time.gmtime())
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at": stamp,
        "test_file": str(args.test_file),
        "baseline": baseline,
        "runs": {name: metrics for name, metrics in results},
    }
    json_path = out_dir / f"benchmark_{stamp}.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {json_path}")

    if not args.no_markdown:
        table = _markdown(results, baseline)
        md_path = out_dir / f"BENCHMARK_{stamp}.md"
        md_path.write_text(table + "\n", encoding="utf-8")
        print(f"wrote {md_path}\n")
        print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
