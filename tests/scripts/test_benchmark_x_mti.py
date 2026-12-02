"""Tests for the multi-run benchmark table builder."""

from __future__ import annotations

import json
import sys
from pathlib import Path

MBI_ROOT = Path(__file__).resolve().parents[2]
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from tools.local_finetune.benchmark_x_mti import _markdown, main  # noqa: E402


def _report(metrics: dict[str, float]) -> dict[str, object]:
    return {"metrics": metrics}


def test_markdown_marks_improvement_and_regression() -> None:
    results = [
        ("base", {"disp_f1": 0.55, "latency_ms_p50": 1200.0, "schema_valid_rate": 1.0}),
        ("cand", {"disp_f1": 0.86, "latency_ms_p50": 3100.0, "schema_valid_rate": 0.9967}),
    ]
    table = _markdown(results, "base")
    assert "| Metric | base | cand | Δ cand vs base |" in table
    disp_row = next(line for line in table.splitlines() if line.startswith("| disp_f1"))
    assert "+0.3100 ✅" in disp_row
    lat_row = next(line for line in table.splitlines() if line.startswith("| latency p50"))
    assert "+1900 ⚠️" in lat_row
    schema_row = next(line for line in table.splitlines() if line.startswith("| schema_valid"))
    assert "-0.0033 ⚠️" in schema_row


def test_main_merges_reports_and_writes_files(tmp_path: Path) -> None:
    base = tmp_path / "base.json"
    cand = tmp_path / "cand.json"
    base.write_text(json.dumps(_report({"disp_f1": 0.5, "samples": 301})), encoding="utf-8")
    cand.write_text(json.dumps(_report({"disp_f1": 0.9, "samples": 301})), encoding="utf-8")
    out_dir = tmp_path / "out"

    code = main(
        [
            "--run",
            f"base={base}",
            "--run",
            f"cand={cand}",
            "--out-dir",
            str(out_dir),
        ]
    )

    assert code == 0
    (report_path,) = out_dir.glob("benchmark_*.json")
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert payload["baseline"] == "base"
    assert payload["runs"]["cand"]["disp_f1"] == 0.9
    (md_path,) = out_dir.glob("BENCHMARK_*.md")
    assert "| disp_f1 (macro) | 0.5000 | 0.9000 | +0.4000 ✅ |" in md_path.read_text(
        encoding="utf-8"
    )


def test_main_rejects_unknown_baseline(tmp_path: Path) -> None:
    base = tmp_path / "base.json"
    base.write_text(json.dumps(_report({"disp_f1": 0.5})), encoding="utf-8")
    try:
        main(["--run", f"base={base}", "--baseline", "nope", "--out-dir", str(tmp_path / "o")])
    except SystemExit as exc:
        assert "unknown baseline" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected SystemExit for unknown baseline")
