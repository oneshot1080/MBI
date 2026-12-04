#!/usr/bin/env python3
"""Export the x-mti-news gold labels into fine-tuning JSONL files.

Inputs (under ``data/x-mti-news/work/gold_labeling/``):

- ``input_3000.json``   : the 3,000 preprocessed atomic items (source text + metadata)
- ``merged_valid.json`` : the reviewed gold labels (4-rule v2 Sparse JSON v2)
- ``system_prompt.txt`` : the single serving system prompt

Outputs (under ``data/x-mti-news/finetune/``):

- ``gold_3000_full.jsonl`` : every sample, ``messages`` + ``meta``
- ``train.jsonl`` / ``test.jsonl`` : cluster-disjoint split
- ``train_upload.jsonl``  : messages-only file uploaded to Colab
- ``system_prompt.txt``
- ``dataset_summary.json`` in the work dir

The test split is *frozen*: when ``test.jsonl`` already exists, its message ids
are reused so a retrained model is scored against exactly the same samples as
the previous version. Every sample is validated through
``expand_sparse_extraction`` (the serving-time decoder) before export.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

MBI_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from mbi.adapters.analysis.sparse_codec import expand_sparse_extraction  # noqa: E402

WORK_DIR = MBI_ROOT / "data/x-mti-news/work/gold_labeling"
OUT_DIR = MBI_ROOT / "data/x-mti-news/finetune"

DEFAULT_RULES = ("vulnerability", "malware", "cyber-intrusion", "vendor-bulletin")


def _user_prompt(item: dict[str, Any]) -> str:
    return f"Message ID: {item['synthetic_obs_id']}\n{item['clean_text'].strip()}"


def _meta(item: dict[str, Any], label: dict[str, Any]) -> dict[str, Any]:
    disposition = "matched" if label.get("d") == "M" else "excluded"
    rules = [r for r in label.get("r") or () if r in DEFAULT_RULES]
    if disposition == "matched" and not rules:
        raise ValueError(f"{item['synthetic_obs_id']}: matched without a valid rule")
    return {
        "message_id": int(item["synthetic_obs_id"]),
        "item_key": item["item_key"],
        "source_uid": item["source_uid"],
        "parent_msg_id": item["parent_msg_id"],
        "published_at": item.get("published_at"),
        "x_url": item["x_url"],
        "x_handle": item.get("x_handle"),
        "tweet_id": str(item["tweet_id"]),
        "dedup_cluster_id": item["dedup_cluster_id"],
        "source_tier": item.get("source_tier"),
        "action_reason": item.get("action_reason"),
        "gt_disposition": disposition,
        "gt_rules": rules if disposition == "matched" else [],
        "gt_tags": list(label.get("g") or ()) if disposition == "matched" else [],
        "gt_cves": list(label.get("c") or ()),
        "label_tier": "gold",
        "teacher_model": "antigravity-pro-workflow",
    }


def _record(item: dict[str, Any], label: dict[str, Any], system_prompt: str) -> dict[str, Any]:
    target = {"a": [dict(label, id=int(item["synthetic_obs_id"]))]}
    return {
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": _user_prompt(item)},
            {
                "role": "assistant",
                "content": json.dumps(target, ensure_ascii=False, separators=(",", ":")),
            },
        ],
        "meta": _meta(item, label),
    }


def _existing_test_ids(path: Path) -> list[int]:
    if not path.exists():
        return []
    ids: list[int] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            ids.append(int(json.loads(line)["meta"]["message_id"]))
    return ids


def _cluster_split(
    records: list[dict[str, Any]], test_size: int, seed: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split by dedup cluster so no incident leaks across train/test."""
    import random

    rng = random.Random(seed)
    by_cluster: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        by_cluster.setdefault(str(rec["meta"]["dedup_cluster_id"]), []).append(rec)
    clusters = sorted(by_cluster)
    rng.shuffle(clusters)
    test: list[dict[str, Any]] = []
    for cluster in clusters:
        if len(test) >= test_size:
            break
        test.extend(by_cluster[cluster])
    test_ids = {id(rec) for rec in test}
    train = [rec for rec in records if id(rec) not in test_ids]
    return train, test


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, default=WORK_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--test-size", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--freeze-test",
        action="store_true",
        default=True,
        help="reuse message ids of the existing test.jsonl (default)",
    )
    parser.add_argument(
        "--no-freeze-test",
        dest="freeze_test",
        action="store_false",
        help="rebuild the test split from scratch with --seed",
    )
    args = parser.parse_args(argv)

    items = json.loads((args.work_dir / "input_3000.json").read_text(encoding="utf-8"))
    labels = json.loads((args.work_dir / "merged_valid.json").read_text(encoding="utf-8"))
    system_prompt = (args.work_dir / "system_prompt.txt").read_text(encoding="utf-8").strip()

    missing = [str(it["synthetic_obs_id"]) for it in items if str(it["synthetic_obs_id"]) not in labels]
    if missing:
        raise SystemExit(f"gold labels missing for {len(missing)} items, e.g. {missing[:5]}")

    records: list[dict[str, Any]] = []
    codec_errors: list[str] = []
    for item in items:
        label = labels[str(item["synthetic_obs_id"])]
        try:
            expand_sparse_extraction(
                {"a": [dict(label, id=int(item["synthetic_obs_id"]))]},
                expected_ids={int(item["synthetic_obs_id"])},
            )
        except Exception as exc:  # noqa: BLE001 - report every codec failure
            codec_errors.append(f"{item['synthetic_obs_id']}: {type(exc).__name__}: {exc}")
            continue
        records.append(_record(item, label, system_prompt))
    if codec_errors:
        raise SystemExit(f"sparse_codec rejected {len(codec_errors)} labels:\n" + "\n".join(codec_errors[:10]))
    if len(records) != len(items):
        raise SystemExit(f"exported {len(records)} of {len(items)} items")

    frozen = _existing_test_ids(args.out_dir / "test.jsonl") if args.freeze_test else []
    if frozen:
        test_ids = set(frozen)
        train = [r for r in records if r["meta"]["message_id"] not in test_ids]
        test = [r for r in records if r["meta"]["message_id"] in test_ids]
        unknown = test_ids - {r["meta"]["message_id"] for r in records}
        if unknown:
            raise SystemExit(f"frozen test ids not in gold: {sorted(unknown)[:5]}")
    else:
        train, test = _cluster_split(records, args.test_size, args.seed)

    train_clusters = {r["meta"]["dedup_cluster_id"] for r in train}
    test_clusters = {r["meta"]["dedup_cluster_id"] for r in test}
    shared_clusters = train_clusters & test_clusters
    if shared_clusters:
        raise SystemExit(f"cluster leakage: {len(shared_clusters)} clusters in both splits")
    train_tweets = {r["meta"]["tweet_id"] for r in train}
    shared_tweets = train_tweets & {r["meta"]["tweet_id"] for r in test}
    if shared_tweets:
        raise SystemExit(f"tweet_id leakage: {len(shared_tweets)} tweets in both splits")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "system_prompt.txt").write_text(system_prompt + "\n", encoding="utf-8")

    def _write(path: Path, rows: list[dict[str, Any]], messages_only: bool = False) -> None:
        with path.open("w", encoding="utf-8") as handle:
            for row in rows:
                payload = {"messages": row["messages"]} if messages_only else row
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")

    _write(args.out_dir / "gold_3000_full.jsonl", records)
    _write(args.out_dir / "train.jsonl", train)
    _write(args.out_dir / "test.jsonl", test)
    _write(args.out_dir / "train_upload.jsonl", train, messages_only=True)

    summary = {
        "items": len(records),
        "train": len(train),
        "test": len(test),
        "frozen_test": bool(frozen),
        "train_clusters": len(train_clusters),
        "test_clusters": len(test_clusters),
        "disposition": {
            split: {
                "matched": sum(1 for r in rows if r["meta"]["gt_disposition"] == "matched"),
                "excluded": sum(1 for r in rows if r["meta"]["gt_disposition"] == "excluded"),
            }
            for split, rows in (("all", records), ("train", train), ("test", test))
        },
        "rules": {
            rule: sum(1 for r in records if rule in r["meta"]["gt_rules"]) for rule in DEFAULT_RULES
        },
        "codec_validated": len(records),
    }
    (args.work_dir / "dataset_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
