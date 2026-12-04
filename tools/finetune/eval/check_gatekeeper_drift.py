"""Report Stage-1 Gatekeeper drift: artifact metadata vs the live operational sample.

Read-only. It never mutates state and never starts the runtime:

    python tools/finetune/eval/check_gatekeeper_drift.py --profile mti

Exit code 1 means "retrain or retune the artifact": the measured catch rate on
known ``excluded`` messages dropped below ``--min-catch`` or the artifact was
trained on far fewer samples than the channel now carries.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

MBI_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from mbi.adapters.analysis.gatekeeper import (  # noqa: E402
    Stage1Gatekeeper,
    gatekeeper_setup_problems,
    load_linear_artifact,
)
from mbi.adapters.analysis.openai_client import load_gatekeeper_config  # noqa: E402

POSITIVE_DECISIONS = frozenset(
    {"new_incident", "material_update", "duplicate", "duplicate_observation"}
)


def load_labelled_sample(
    db_path: Path, limit: int | None = None
) -> list[tuple[str, str | None]]:
    """Return (raw_text, decision) pairs from the operational store."""
    if not db_path.is_file():
        raise SystemExit(f"missing operational store: {db_path}")
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        query = (
            "SELECT m.raw_text, o.decision FROM raw_messages m "
            "LEFT JOIN observations o ON o.message_id = m.message_id "
            "WHERE m.raw_text IS NOT NULL AND LENGTH(TRIM(m.raw_text)) > 0 "
            "ORDER BY m.message_id DESC"
        )
        if limit is not None:
            query += f" LIMIT {int(limit)}"
        return [(str(text), decision) for text, decision in connection.execute(query)]
    finally:
        connection.close()


def summarize(
    sample: Sequence[tuple[str, str | None]], decisions: Sequence[Any]
) -> dict[str, float | int]:
    """Measure how the current artifact would treat the labelled sample."""
    totals = {
        "messages": len(sample),
        "filtered": 0,
        "hard_passed": 0,
        "excluded": 0,
        "excluded_filtered": 0,
        "positives": 0,
        "positives_kept": 0,
        "bytes_total": 0,
        "bytes_filtered": 0,
    }
    for (text, decision), verdict in zip(sample, decisions):
        size = len(text)
        totals["bytes_total"] += size
        if verdict.reason == "hard_pass":
            totals["hard_passed"] += 1
        if not verdict.passed:
            totals["filtered"] += 1
            totals["bytes_filtered"] += size
        if decision == "excluded":
            totals["excluded"] += 1
            totals["excluded_filtered"] += int(not verdict.passed)
        elif decision in POSITIVE_DECISIONS:
            totals["positives"] += 1
            totals["positives_kept"] += int(verdict.passed)
    totals["catch_rate"] = (
        round(totals["excluded_filtered"] / totals["excluded"], 4) if totals["excluded"] else 0.0
    )
    totals["recall"] = (
        round(totals["positives_kept"] / totals["positives"], 4) if totals["positives"] else 0.0
    )
    totals["filtered_rate"] = (
        round(totals["filtered"] / totals["messages"], 4) if totals["messages"] else 0.0
    )
    totals["bytes_saved_rate"] = (
        round(totals["bytes_filtered"] / totals["bytes_total"], 4) if totals["bytes_total"] else 0.0
    )
    return totals


def artifact_metadata(path: Path) -> dict[str, float | int | str]:
    artifact = load_linear_artifact(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        "model_id": str(raw.get("model_id", "unknown")),
        "threshold": artifact.threshold,
        "train_samples": int(raw.get("train_samples", 0) or 0),
        "train_positive": int(raw.get("train_positive", 0) or 0),
        "oof_roc_auc": float(raw.get("oof_roc_auc", 0.0) or 0.0),
    }


def drift_warnings(
    metrics: dict[str, float | int],
    metadata: dict[str, float | int | str],
    *,
    min_catch: float,
) -> list[str]:
    warnings: list[str] = []
    if metrics["messages"] == 0:
        return ["no labelled sample to compare against"]
    if float(metrics["catch_rate"]) < min_catch:
        warnings.append(
            f"catch rate on excluded messages is {metrics['catch_rate']:.1%} < {min_catch:.0%}"
        )
    if int(metadata["train_samples"]) * 2 < int(metrics["messages"]):
        warnings.append(
            f"artifact trained on {metadata['train_samples']} samples, "
            f"the live sample already has {metrics['messages']}"
        )
    if float(metrics["recall"]) < 0.95:
        warnings.append(f"recall on positives dropped to {metrics['recall']:.1%}")
    return warnings


def _print_report(
    profile: str,
    metrics: dict[str, float | int],
    metadata: dict[str, float | int | str],
    warnings: Sequence[str],
) -> None:
    print(f"gatekeeper drift report — profile {profile}")
    print(f"  artifact: {metadata['model_id']} trained on {metadata['train_samples']} samples")
    print(
        f"  artifact: oof_auc={metadata['oof_roc_auc']} threshold={metadata['threshold']}"
    )
    print(f"  sample: {metrics['messages']} messages, {metrics['excluded']} excluded")
    print(
        f"  filtered: {metrics['filtered']} ({metrics['filtered_rate']:.1%}) "
        f"+ {metrics['hard_passed']} hard-pass bypasses"
    )
    print(
        f"  catch rate on excluded: {metrics['catch_rate']:.1%} | "
        f"recall on positives: {metrics['recall']:.1%}"
    )
    print(f"  payload bytes saved: {metrics['bytes_saved_rate']:.1%}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    if not warnings:
        print("  OK: no drift detected")


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report Stage-1 gatekeeper drift (read-only)")
    parser.add_argument("--profile", default="mti")
    parser.add_argument("--limit", type=int, default=2000)
    parser.add_argument("--min-catch", type=float, default=0.35)
    parser.add_argument("--models-file", default="")
    args = parser.parse_args(list(argv) if argv is not None else None)

    models_file = (
        Path(args.models_file)
        if args.models_file
        else MBI_ROOT / "config" / "profiles" / args.profile / "models.toml"
    )
    config = load_gatekeeper_config(models_file, MBI_ROOT)
    if not config.enabled:
        print(f"gatekeeper is disabled for profile {args.profile}: nothing to drift-check")
        return 0
    problems = gatekeeper_setup_problems(config)
    if problems:
        print("gatekeeper cannot run, drift is meaningless:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    sample = load_labelled_sample(
        MBI_ROOT / "data" / args.profile / "state.sqlite", limit=args.limit
    )
    gatekeeper = Stage1Gatekeeper(config)
    decisions = [gatekeeper.evaluate_text(text) for text, _decision in sample]
    metrics = summarize(sample, decisions)
    metadata = artifact_metadata(Path(config.classifier_path))
    warnings = drift_warnings(metrics, metadata, min_catch=args.min_catch)
    _print_report(args.profile, metrics, metadata, warnings)
    return 1 if warnings else 0


if __name__ == "__main__":
    raise SystemExit(main())
