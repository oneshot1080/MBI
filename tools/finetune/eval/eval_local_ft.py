"""Evaluate a locally fine-tuned MBI extractor against the gold test split.

Scores an OpenAI-compatible endpoint (``llama-server``) or a saved responses file
against ``data/x-mti-news/finetune/test.jsonl`` on the metrics that decide whether
a 2B/3B student model is good enough to replace the cloud LLM on the ``extract``
stage:

- ``schema_valid``   : output parses and survives ``expand_sparse_extraction``.
- ``disp_f1``        : macro F1 of the ``M``/``E`` disposition.
- ``rule_acc``       : primary 4-rule id correct (over gold ``M`` samples).
- ``cve_recall``     : identifiers from the *source text* that the model emitted.
- ``hallucination``  : predicted CVE/entity strings that are absent from the source.
- ``summary_ok``     : deterministic heuristic for a usable 1-2 sentence Vietnamese ``s``.
- ``msgs_per_min``   : throughput actually measured against the endpoint.

Usage:
    python tools/finetune/eval/eval_local_ft.py --base-url http://127.0.0.1:18080/v1
    python tools/finetune/eval/eval_local_ft.py --responses-file responses.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MBI_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

import requests  # noqa: E402

from mbi.adapters.analysis.sparse_codec import expand_sparse_extraction  # noqa: E402

DEFAULT_TEST_FILE = MBI_ROOT / "data/x-mti-news/finetune/test.jsonl"
DEFAULT_REPORT = MBI_ROOT / "data/x-mti-news/work/gold_labeling/eval_local_ft_report.json"
DEFAULT_BASE_URL = "http://127.0.0.1:18080/v1"
VALID_RULES = ("vulnerability", "malware", "cyber-intrusion", "vendor-bulletin")

# Non-ASCII hyphen look-alikes appear in the upstream X bot text; canonicalize
# before deciding whether an identifier/entity is "grounded" in the source.
_DASH_VARIANTS = dict.fromkeys(
    (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212, 0xFE63, 0xFF0D), "-"
)
_ID_RE = re.compile(r"(?:CVE-\d{4}-\d{4,7}|GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4})", re.I)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


# --------------------------------------------------------------------------- data
@dataclass(frozen=True, slots=True)
class Sample:
    message_id: int
    system_prompt: str
    user_content: str
    gt_disposition: str
    gt_rules: tuple[str, ...]
    gt_cves: tuple[str, ...]
    source_ids: frozenset[str]


def load_samples(path: Path, limit: int | None = None) -> list[Sample]:
    samples: list[Sample] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        messages = rec["messages"]
        meta = rec["meta"]
        source_ids = frozenset(
            m.group(0).upper() for m in _ID_RE.finditer(canonicalize(messages[1]["content"]))
        )
        samples.append(
            Sample(
                message_id=int(meta["message_id"]),
                system_prompt=str(messages[0]["content"]),
                user_content=str(messages[1]["content"]),
                gt_disposition=str(meta["gt_disposition"]),
                gt_rules=tuple(str(r) for r in meta.get("gt_rules") or ()),
                gt_cves=tuple(str(c).upper() for c in meta.get("gt_cves") or ()),
                source_ids=source_ids,
            )
        )
        if limit is not None and len(samples) >= limit:
            break
    return samples


def canonicalize(text: str) -> str:
    return text.translate(_DASH_VARIANTS)


# ---------------------------------------------------------------------- parsing
def extract_json_object(raw: str) -> dict[str, Any] | None:
    """Pull the first JSON object out of a model response (tolerates fences/prose)."""
    text = _FENCE_RE.sub("", raw.strip())
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        escaped = False
        for idx in range(start, len(text)):
            ch = text[idx]
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(text[start : idx + 1])
                    except json.JSONDecodeError:
                        break
                    return parsed if isinstance(parsed, dict) else None
        start = text.find("{", start + 1)
    return None


def _first_item(parsed: dict[str, Any]) -> dict[str, Any] | None:
    raw_items = parsed.get("a")
    if isinstance(raw_items, list) and raw_items and isinstance(raw_items[0], dict):
        return dict(raw_items[0])
    if isinstance(raw_items, dict) and raw_items:
        first = next(iter(raw_items.values()))
        return dict(first) if isinstance(first, dict) else None
    accounts = parsed.get("accounts")
    if isinstance(accounts, dict) and accounts:
        first = next(iter(accounts.values()))
        if isinstance(first, dict):
            return dict(first)
    return None


def _str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if str(v).strip()]


# ---------------------------------------------------------------------- scoring
@dataclass(slots=True)
class Score:
    message_id: int
    schema_valid: bool
    schema_error: str = ""
    pred_disposition: str = ""
    pred_rules: tuple[str, ...] = ()
    pred_ids: tuple[str, ...] = ()
    pred_summary: str = ""
    pred_entities: tuple[str, ...] = ()
    disp_ok: bool = False
    rule_ok: bool = False
    cve_gt_hits: int = 0
    cve_gt_total: int = 0
    cve_hallucinated: int = 0
    vuln_source_total: int = 0
    vuln_source_hits: int = 0
    entity_hallucinated: int = 0
    summary_checked: bool = False
    summary_ok: bool = False
    latency_ms: float = 0.0
    completion_tokens: int = 0
    raw: str = ""


def _disposition(raw: Any) -> str:
    value = str(raw or "").strip().upper()
    return {"M": "matched", "E": "excluded", "D": "duplicate"}.get(value, "")


def score_response(sample: Sample, raw: str) -> Score:
    """Score one model response against its gold sample (pure function)."""
    score = Score(message_id=sample.message_id, schema_valid=False, raw=raw)
    parsed = extract_json_object(raw)
    if parsed is None:
        score.schema_error = "no JSON object in response"
        return score
    try:
        expand_sparse_extraction(parsed, expected_ids={sample.message_id})
    except Exception as exc:  # noqa: BLE001 - codec raises varied validation errors
        score.schema_error = f"{type(exc).__name__}: {exc}"
        return score

    item = _first_item(parsed)
    if item is None:
        score.schema_error = "no item object in sparse payload"
        return score

    score.schema_valid = True
    score.pred_disposition = _disposition(item.get("d"))
    score.pred_rules = tuple(r for r in _str_list(item.get("r")) if r in VALID_RULES)
    score.pred_ids = tuple(sorted({c.upper() for c in _str_list(item.get("c"))}))
    score.pred_summary = str(item.get("s") or "").strip()
    entities: list[str] = []
    for key in ("p", "m", "t", "v"):
        entities.extend(_str_list(item.get(key)))
    score.pred_entities = tuple(entities)

    score.disp_ok = score.pred_disposition == sample.gt_disposition
    gt_primary = sample.gt_rules[0] if sample.gt_rules else ""
    score.rule_ok = (
        bool(gt_primary) and bool(score.pred_rules) and score.pred_rules[0] == gt_primary
    )

    pred_ids = set(score.pred_ids)
    gt_ids = set(sample.gt_cves)
    score.cve_gt_hits = len(pred_ids & gt_ids)
    score.cve_gt_total = len(gt_ids)
    score.cve_hallucinated = len(pred_ids - sample.source_ids)
    if "vulnerability" in sample.gt_rules:
        score.vuln_source_total = len(sample.source_ids)
        score.vuln_source_hits = len(pred_ids & sample.source_ids)

    haystack = canonicalize(sample.user_content).casefold()
    score.entity_hallucinated = sum(1 for ent in entities if not _entity_grounded(ent, haystack))

    # Excluded items legitimately carry no summary, so only gold-matched items are checked.
    if sample.gt_disposition == "matched":
        score.summary_checked = True
        words = score.pred_summary.split()
        score.summary_ok = (
            15 <= len(score.pred_summary) <= 400
            and len(words) >= 6
            and not score.pred_summary.startswith(("{", "`"))
        )
    return score


_TOKEN_SPLIT_RE = re.compile(r"[^\w\u00c0-\u1ef9]+", re.UNICODE)


def _entity_grounded(entity: str, haystack: str) -> bool:
    """A labelled entity counts as grounded when one of its own words appears in the source.

    Vendor/product labels are normalized (``Linux; Kernel`` vs a source saying
    ``Linux Kernel``), so literal whole-string matching would flag correct labels.
    """
    lowered = canonicalize(entity).casefold()
    if lowered in haystack:
        return True
    return any(
        token and len(token) >= 3 and token in haystack for token in _TOKEN_SPLIT_RE.split(lowered)
    )


def _macro_f1(predicted: Sequence[str], labels: Sequence[str], gold: Sequence[str]) -> float:
    """Macro F1 over the labels that actually occur in gold.

    Classes with no gold support are skipped: on a tiny slice (or a split that
    happens to hold one class) counting them as F1=0 would punish a perfect model.
    """
    f1s: list[float] = []
    for label in labels:
        tp = sum(1 for p, g in zip(predicted, gold) if p == label and g == label)
        fp = sum(1 for p, g in zip(predicted, gold) if p == label and g != label)
        fn = sum(1 for p, g in zip(predicted, gold) if p != label and g == label)
        if tp + fn == 0:
            continue
        if tp == 0:
            f1s.append(0.0)
            continue
        precision = tp / (tp + fp)
        recall = tp / (tp + fn)
        f1s.append(2 * precision * recall / (precision + recall))
    return sum(f1s) / len(f1s) if f1s else 0.0


def aggregate(
    samples: Sequence[Sample], scores: Sequence[Score], elapsed_s: float
) -> dict[str, Any]:
    """Aggregate per-sample scores into the report metrics."""
    predicted_disp: list[str] = [s.pred_disposition for s in scores]
    gold_disp: list[str] = [s.gt_disposition for s in samples]
    matched_idx = [i for i, s in enumerate(samples) if s.gt_disposition == "matched"]

    gt_hits = sum(s.cve_gt_hits for s in scores)
    gt_total = sum(s.cve_gt_total for s in scores)
    pred_total = sum(len(s.pred_ids) for s in scores)
    hallu = sum(s.cve_hallucinated for s in scores)
    vuln_hits = sum(s.vuln_source_hits for s in scores)
    vuln_total = sum(s.vuln_source_total for s in scores)
    entity_hallu = sum(s.entity_hallucinated for s in scores)
    entity_total = sum(len(s.pred_entities) for s in scores)
    summary_checked = sum(1 for s in scores if s.summary_checked)
    latencies = sorted(s.latency_ms for s in scores if s.latency_ms > 0)

    return {
        "samples": len(samples),
        "schema_valid_rate": _rate(sum(1 for s in scores if s.schema_valid), len(scores)),
        "disp_accuracy": _rate(sum(1 for s in scores if s.disp_ok), len(scores)),
        "disp_f1": round(_macro_f1(predicted_disp, ["matched", "excluded"], gold_disp), 4),
        "rule_acc": _rate(sum(1 for i in matched_idx if scores[i].rule_ok), len(matched_idx)),
        "cve_recall": _ratio(gt_hits, gt_total),
        "cve_precision": _ratio(gt_hits, pred_total),
        "cve_hallucinated": hallu,
        "cve_gt_total": gt_total,
        "cve_pred_total": pred_total,
        "vuln_source_cve_total": vuln_total,
        "vuln_source_cve_recall": _ratio(vuln_hits, vuln_total),
        "entity_grounded_rate": _ratio(entity_total - entity_hallu, entity_total),
        "entity_hallucinated": entity_hallu,
        "summary_ok_rate": _rate(sum(1 for s in scores if s.summary_ok), summary_checked),
        "msgs_per_min": round(len(scores) / elapsed_s * 60, 1) if elapsed_s > 0 else 0.0,
        "latency_ms_p50": latencies[len(latencies) // 2] if latencies else 0.0,
        "latency_ms_p95": latencies[int(0.95 * (len(latencies) - 1))] if latencies else 0.0,
        "completion_tokens": sum(s.completion_tokens for s in scores),
        "schema_errors": [
            {"message_id": s.message_id, "error": s.schema_error} for s in scores if s.schema_error
        ][:10],
        "failures": [
            {
                "message_id": s.message_id,
                "gold": samples[i].gt_disposition
                + ("/" + samples[i].gt_rules[0] if samples[i].gt_rules else ""),
                "pred": s.pred_disposition + ("/" + s.pred_rules[0] if s.pred_rules else ""),
                "summary": s.pred_summary[:120],
            }
            for i, s in enumerate(scores)
            if s.schema_valid and not (s.disp_ok and (not samples[i].gt_rules or s.rule_ok))
        ][:15],
    }


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def _ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 1.0


# --------------------------------------------------------------------- endpoint
def _resolve_model(base_url: str, model: str | None, timeout: float) -> str:
    if model:
        return model
    try:
        resp = requests.get(f"{base_url.rstrip('/')}/models", timeout=timeout)
        payload = resp.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, list) and data and isinstance(data[0], dict) and data[0].get("id"):
            return str(data[0]["id"])
    except (requests.RequestException, ValueError, KeyError):
        pass
    return "local"


def query_endpoint(
    sample: Sample,
    *,
    base_url: str,
    model: str,
    timeout: float,
    max_tokens: int,
    temperature: float,
) -> tuple[str, int, float]:
    """POST one chat completion; return (content, completion_tokens, latency_ms)."""
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": sample.system_prompt},
            {"role": "user", "content": sample.user_content},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    started = time.perf_counter()
    resp = requests.post(f"{base_url.rstrip('/')}/chat/completions", json=payload, timeout=timeout)
    latency_ms = (time.perf_counter() - started) * 1000
    resp.raise_for_status()
    body = resp.json()
    try:
        content = str(body["choices"][0]["message"].get("content") or "")
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"unexpected completion payload: {body!r}") from exc
    usage = body.get("usage") or {}
    return content, int(usage.get("completion_tokens") or 0), latency_ms


def _load_responses(path: Path) -> dict[int, str]:
    responses: dict[int, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        responses[int(rec["message_id"])] = str(rec.get("response") or "")
    return responses


# ------------------------------------------------------------------------- gates
# Every gate is "metric >= threshold". ``msgs_per_min`` stays at 0 in offline
# (``--responses-file``) mode and is skipped there instead of failing the run.
DEFAULT_GATES = {
    "schema_valid_rate": 0.99,
    "disp_f1": 0.90,
    "rule_acc": 0.85,
    "cve_recall": 0.95,
    "cve_precision": 0.95,
    "vuln_source_cve_recall": 0.95,
    "summary_ok_rate": 0.90,
    "msgs_per_min": 30.0,
}


def check_gates(metrics: dict[str, Any], gates: dict[str, float]) -> list[str]:
    violations: list[str] = []
    for key, threshold in gates.items():
        value = float(metrics.get(key) or 0.0)
        if key == "msgs_per_min" and value == 0.0:
            continue  # offline scoring has no throughput measurement
        if value < threshold:
            violations.append(f"{key}={value} < {threshold}")
    return violations


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    defaults = DEFAULT_GATES
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--test-file", type=Path, default=DEFAULT_TEST_FILE)
    p.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p.add_argument("--model", default=None)
    p.add_argument(
        "--responses-file",
        type=Path,
        default=None,
        help="score saved responses instead of calling the endpoint",
    )
    p.add_argument(
        "--save-responses",
        type=Path,
        default=None,
        help="write raw model outputs as JSONL so the run can be re-scored later",
    )
    p.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--concurrency", type=int, default=2)
    p.add_argument("--timeout", type=float, default=120.0)
    p.add_argument("--max-tokens", type=int, default=512)
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--no-gate", action="store_true", help="report only, never fail the run")
    for key, value in defaults.items():
        p.add_argument(f"--min-{key.replace('_', '-')}", type=float, default=value)
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    samples = load_samples(args.test_file, args.limit)
    if not samples:
        print(f"no samples loaded from {args.test_file}", file=sys.stderr)
        return 2

    scores: list[Score] = []
    started = time.perf_counter()
    if args.responses_file:
        responses = _load_responses(args.responses_file)
        for sample in samples:
            raw = responses.get(sample.message_id, "")
            score = score_response(sample, raw)
            if not score.schema_valid and not score.schema_error:
                score.schema_error = "missing saved response"
            scores.append(score)
    else:
        model = _resolve_model(args.base_url, args.model, args.timeout)

        def _run(sample: Sample) -> Score:
            try:
                content, tokens, latency = query_endpoint(
                    sample,
                    base_url=args.base_url,
                    model=model,
                    timeout=args.timeout,
                    max_tokens=args.max_tokens,
                    temperature=args.temperature,
                )
            except (requests.RequestException, ValueError) as exc:
                failed = score_response(sample, "")
                failed.schema_error = f"endpoint error: {type(exc).__name__}: {exc}"
                return failed
            score = score_response(sample, content)
            score.completion_tokens = tokens
            score.latency_ms = round(latency, 1)
            return score

        with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
            scores = list(pool.map(_run, samples))
    elapsed = 0.0 if args.responses_file else time.perf_counter() - started

    metrics = aggregate(samples, scores, elapsed)
    gates = {key: getattr(args, f"min_{key}") for key in DEFAULT_GATES}
    violations = [] if args.no_gate else check_gates(metrics, gates)
    report = {
        "test_file": str(args.test_file),
        "base_url": None if args.responses_file else args.base_url,
        "model": args.model,
        "gates": gates,
        "gate_violations": violations,
        "saved_responses": str(args.save_responses) if args.save_responses else None,
        "metrics": metrics,
        "scores": [
            {
                "message_id": s.message_id,
                "schema_valid": s.schema_valid,
                "pred_disposition": s.pred_disposition,
                "pred_rules": list(s.pred_rules),
                "pred_ids": list(s.pred_ids),
                "summary_ok": s.summary_ok,
                "schema_error": s.schema_error,
            }
            for s in scores
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.save_responses is not None:
        args.save_responses.parent.mkdir(parents=True, exist_ok=True)
        with args.save_responses.open("w", encoding="utf-8") as handle:
            for score in scores:
                handle.write(
                    json.dumps(
                        {"message_id": score.message_id, "response": score.raw},
                        ensure_ascii=False,
                    )
                    + "\n"
                )

    print(
        json.dumps(
            {"metrics": metrics, "gate_violations": violations}, ensure_ascii=False, indent=2
        )
    )
    if violations:
        print(f"GATE FAILED: {len(violations)} metric(s) below threshold", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
