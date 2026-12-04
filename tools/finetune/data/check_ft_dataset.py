"""Pre-flight contract check for the MBI fine-tuning JSONL before it goes to Colab.

Fails fast (exit 1) on the things that silently poison a LoRA run but never show up
in the loss curve:

- row/message shape and identical system prompt on every row (train/serve parity);
- assistant content parses as sparse v2 JSON and survives ``expand_sparse_extraction``;
- ``E`` rows carry no summary, ``M`` rows carry a usable Vietnamese summary;
- every identifier in ``c`` is present verbatim in the user turn (no invented CVEs);
- no duplicate ``message_id``, and no cluster/tweet overlap between train and test;
- sequence length: char statistics always, real tokenizer statistics when one is
  given (``--tokenizer``), plus the number of rows over the training budget.

Run locally and again on the Colab VM (the tokenizer is there):

    python tools/finetune/data/check_ft_dataset.py \
        --file data/x-mti-news/finetune/train.jsonl \
        --test-file data/x-mti-news/finetune/test.jsonl \
        --system-prompt data/x-mti-news/finetune/system_prompt.txt \
        --tokenizer unsloth/Qwen3.5-2B --max-seq-length 2560
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MBI_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

_expand_sparse_extraction: Callable[..., object] | None
try:  # full repo present (local dev): use the exact serving-time codec
    from mbi.adapters.analysis.sparse_codec import (
        expand_sparse_extraction as _expand_sparse_extraction,
    )
except ImportError:  # Colab only receives tools/, so fall back to a minimal contract
    _expand_sparse_extraction = None

_DASH_VARIANTS = dict.fromkeys(
    (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212, 0xFE63, 0xFF0D), "-"
)
VALID_TAGS = frozenset(
    {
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
    }
)
VALID_RULES = frozenset({"vulnerability", "malware", "cyber-intrusion", "vendor-bulletin"})


def canonicalize(text: str) -> str:
    return text.translate(_DASH_VARIANTS)


@dataclass(slots=True)
class RowIssue:
    line: int
    message_id: int | None
    problem: str


@dataclass(slots=True)
class Row:
    line: int
    message_id: int | None
    system: str
    user: str
    assistant: str
    cluster_id: str
    tweet_id: str


@dataclass(slots=True)
class DatasetReport:
    path: str
    rows: list[Row] = field(default_factory=list)
    issues: list[RowIssue] = field(default_factory=list)
    disposition: Counter[str] = field(default_factory=Counter)
    rules: Counter[str] = field(default_factory=Counter)
    tags: Counter[str] = field(default_factory=Counter)
    length_chars: list[int] = field(default_factory=list)
    length_tokens: list[int] = field(default_factory=list)
    duplicates: list[int] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues and not self.duplicates


def _read_rows(path: Path) -> DatasetReport:
    report = DatasetReport(path=str(path))
    seen: dict[int, int] = {}
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            report.issues.append(RowIssue(idx, None, f"invalid JSON: {exc}"))
            continue
        messages = rec.get("messages")
        meta = rec.get("meta") or {}
        if not isinstance(messages, list) or len(messages) != 3:
            report.issues.append(RowIssue(idx, None, "expected exactly 3 messages"))
            continue
        roles = [str(m.get("role", "")) for m in messages if isinstance(m, dict)]
        if roles != ["system", "user", "assistant"]:
            report.issues.append(RowIssue(idx, None, f"unexpected roles: {roles}"))
            continue
        message_id: int | None
        try:
            message_id = int(meta["message_id"]) if "message_id" in meta else None
        except (TypeError, ValueError):
            message_id = None
        row = Row(
            line=idx,
            message_id=message_id,
            system=str(messages[0].get("content") or ""),
            user=str(messages[1].get("content") or ""),
            assistant=str(messages[2].get("content") or ""),
            cluster_id=str(meta.get("dedup_cluster_id") or ""),
            tweet_id=str(meta.get("tweet_id") or ""),
        )
        report.rows.append(row)
        if message_id is not None:
            if message_id in seen:
                report.issues.append(
                    RowIssue(
                        idx,
                        message_id,
                        f"duplicate message_id (first seen line {seen[message_id]})",
                    )
                )
            seen.setdefault(message_id, idx)
        report.length_chars.append(len(row.system) + len(row.user) + len(row.assistant))
    return report


def _check_excluded_row(report: DatasetReport, row: Row, item: dict[str, Any]) -> None:
    if item.get("s"):
        report.issues.append(RowIssue(row.line, row.message_id, "E row must not carry a summary"))
    if item.get("r"):
        report.issues.append(RowIssue(row.line, row.message_id, "E row must not carry rules"))


def _check_matched_row(report: DatasetReport, row: Row, item: dict[str, Any]) -> None:
    summary = str(item.get("s") or "").strip()
    if len(summary) < 15:
        report.issues.append(
            RowIssue(row.line, row.message_id, "M row needs a summary of >= 15 chars")
        )
    rules = [str(r) for r in item.get("r") or []]
    if not rules:
        report.issues.append(RowIssue(row.line, row.message_id, "M row needs at least one rule"))
    for rule in rules:
        if rule not in VALID_RULES:
            report.issues.append(RowIssue(row.line, row.message_id, f"unknown rule id {rule!r}"))
        report.rules[rule] += 1
    for tag in item.get("g") or []:
        if str(tag) not in VALID_TAGS:
            report.issues.append(RowIssue(row.line, row.message_id, f"unknown tag {tag!r}"))
        report.tags[str(tag)] += 1

    haystack = canonicalize(row.user).casefold()
    for identifier in item.get("c") or []:
        if canonicalize(str(identifier)).casefold() not in haystack:
            report.issues.append(
                RowIssue(
                    row.line, row.message_id, f"identifier not present in source text: {identifier}"
                )
            )


def _validate_sparse_minimal(parsed: dict[str, Any]) -> None:
    """Serving-parity sparse v2 check that works without the MBI package installed.

    Mirrors the essential rules of ``expand_sparse_extraction``: one item per payload,
    a usable ``id``, a known disposition, and rules/summary for ``M``.
    """
    items: Any = parsed.get("a", parsed.get("accounts"))
    if isinstance(items, dict):
        items = [
            {"id": key, **(val if isinstance(val, dict) else {})} for key, val in items.items()
        ]
    if not isinstance(items, list) or not items:
        raise ValueError("missing non-empty 'a' list or mapping")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("item is not an object")
        raw_id = item.get("id", item.get("message_id"))
        if raw_id is None or not str(raw_id).strip().lstrip("-").isdigit():
            raise ValueError(f"item has no numeric id: {raw_id!r}")
        disposition = str(item.get("d", "")).strip().upper()
        if disposition not in ("M", "E", "D"):
            raise ValueError(f"unknown disposition {disposition!r}")
        if disposition == "M":
            rules = item.get("r")
            if not isinstance(rules, list) or not rules:
                raise ValueError("matched item requires a non-empty 'r' list")
            if not str(item.get("s") or "").strip():
                raise ValueError("matched item requires a summary in 's'")
        for key in ("c", "p", "m", "t", "v", "g"):
            if key in item and not isinstance(item[key], list):
                raise ValueError(f"field '{key}' must be a list")


def _parse_assistant(report: DatasetReport, row: Row) -> dict[str, Any] | None:
    try:
        parsed = json.loads(row.assistant)
    except json.JSONDecodeError as exc:
        report.issues.append(RowIssue(row.line, row.message_id, f"assistant is not JSON: {exc}"))
        return None
    if not isinstance(parsed, dict):
        report.issues.append(RowIssue(row.line, row.message_id, "assistant JSON is not an object"))
        return None
    try:
        if _expand_sparse_extraction is None:
            _validate_sparse_minimal(parsed)
        else:
            _expand_sparse_extraction(
                parsed, expected_ids={row.message_id} if row.message_id else None
            )
    except Exception as exc:  # noqa: BLE001 - codec raises varied validation errors
        report.issues.append(
            RowIssue(
                row.line, row.message_id, f"sparse codec rejects row: {type(exc).__name__}: {exc}"
            )
        )
        return None
    return parsed


def _check_assistant(report: DatasetReport, row: Row) -> None:
    parsed = _parse_assistant(report, row)
    if parsed is None:
        return
    items = parsed.get("a")
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        report.issues.append(RowIssue(row.line, row.message_id, "expected exactly one item in 'a'"))
        return
    item: dict[str, Any] = items[0]
    if row.message_id is not None and int(item.get("id", -1)) != row.message_id:
        report.issues.append(RowIssue(row.line, row.message_id, "assistant id != meta.message_id"))

    disposition = str(item.get("d", "")).strip().upper()
    if disposition not in ("M", "E"):
        report.issues.append(
            RowIssue(row.line, row.message_id, f"invalid disposition {disposition!r}")
        )
        return
    report.disposition["matched" if disposition == "M" else "excluded"] += 1
    if disposition == "E":
        _check_excluded_row(report, row, item)
    else:
        _check_matched_row(report, row, item)


def _system_prompt_parity(report: DatasetReport, expected: str | None) -> None:
    if not report.rows:
        return
    unique = {row.system for row in report.rows}
    if len(unique) != 1:
        report.issues.append(
            RowIssue(0, None, f"system prompt differs across rows ({len(unique)} variants)")
        )
    if expected is not None and report.rows[0].system.strip() != expected.strip():
        report.issues.append(RowIssue(0, None, "row system prompt != --system-prompt file"))


def _leakage(train: DatasetReport, test: DatasetReport) -> None:
    train_clusters = {row.cluster_id for row in train.rows if row.cluster_id}
    test_clusters = {row.cluster_id for row in test.rows if row.cluster_id}
    overlap = train_clusters & test_clusters
    if overlap:
        train.issues.append(
            RowIssue(0, None, f"cluster leakage train/test: {len(overlap)} cluster(s)")
        )
    train_tweets = {row.tweet_id for row in train.rows if row.tweet_id}
    test_tweets = {row.tweet_id for row in test.rows if row.tweet_id}
    tweet_overlap = train_tweets & test_tweets
    if tweet_overlap:
        train.issues.append(RowIssue(0, None, f"tweet_id leakage train/test: {len(tweet_overlap)}"))


def _percentile(values: list[int], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))]


def token_lengths(rows: list[Row], tokenizer_name: str) -> list[int]:
    """Measure real chat-template token length; raises if the tokenizer is unavailable."""
    from transformers import AutoTokenizer  # imported lazily: only needed on Colab

    tokenizer = AutoTokenizer.from_pretrained(tokenizer_name)
    lengths: list[int] = []
    for row in rows:
        messages = [
            {"role": "system", "content": row.system},
            {"role": "user", "content": row.user},
            {"role": "assistant", "content": row.assistant},
        ]
        try:
            text = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=False, enable_thinking=False
            )
        except TypeError:
            text = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=False
            )
        lengths.append(len(tokenizer(text, add_special_tokens=False)["input_ids"]))
    return lengths


def summarize(report: DatasetReport, max_seq_length: int) -> dict[str, Any]:
    chars = report.length_chars
    payload: dict[str, Any] = {
        "path": report.path,
        "rows": len(report.rows),
        "issues": len(report.issues),
        "disposition": dict(report.disposition),
        "rules": dict(report.rules),
        "tags": dict(report.tags),
        "chars": {
            "p50": _percentile(chars, 0.50),
            "p95": _percentile(chars, 0.95),
            "max": max(chars) if chars else 0,
        },
        "max_seq_length": max_seq_length,
        "issue_sample": [
            {"line": i.line, "message_id": i.message_id, "problem": i.problem}
            for i in report.issues[:15]
        ],
    }
    if report.length_tokens:
        tokens = report.length_tokens
        payload["tokens"] = {
            "p50": _percentile(tokens, 0.50),
            "p95": _percentile(tokens, 0.95),
            "max": max(tokens),
            "over_budget": sum(1 for t in tokens if t > max_seq_length),
        }
    else:
        payload["tokens"] = {"measured": False, "hint": "pass --tokenizer to measure exactly"}
    return payload


def check(
    path: Path,
    *,
    test_file: Path | None = None,
    system_prompt_file: Path | None = None,
    tokenizer: str | None = None,
    max_seq_length: int = 2560,
) -> tuple[DatasetReport, DatasetReport | None, dict[str, Any]]:
    report = _read_rows(path)
    expected = (
        system_prompt_file.read_text(encoding="utf-8") if system_prompt_file is not None else None
    )
    _system_prompt_parity(report, expected)
    for row in report.rows:
        _check_assistant(report, row)
    if tokenizer:
        report.length_tokens = token_lengths(report.rows, tokenizer)

    test_report: DatasetReport | None = None
    if test_file is not None:
        test_report = _read_rows(test_file)
        for row in test_report.rows:
            _check_assistant(test_report, row)
        _leakage(report, test_report)
    return report, test_report, summarize(report, max_seq_length)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--file", type=Path, required=True)
    p.add_argument("--test-file", type=Path, default=None)
    p.add_argument("--system-prompt", type=Path, default=None)
    p.add_argument("--tokenizer", default=None, help="HF id/path to measure real token lengths")
    p.add_argument("--max-seq-length", type=int, default=2560)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report, test_report, summary = check(
        args.file,
        test_file=args.test_file,
        system_prompt_file=args.system_prompt,
        tokenizer=args.tokenizer,
        max_seq_length=args.max_seq_length,
    )
    payload: dict[str, Any] = {"train": summary}
    ok = report.ok
    if test_report is not None:
        test_summary = summarize(test_report, args.max_seq_length)
        payload["test"] = test_summary
        ok = ok and test_report.ok
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not ok:
        print("DATASET CHECK FAILED", file=sys.stderr)
        return 1
    tokens = summary.get("tokens") or {}
    if tokens.get("over_budget"):
        print(
            f"WARNING: {tokens['over_budget']} row(s) exceed --max-seq-length {args.max_seq_length}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
