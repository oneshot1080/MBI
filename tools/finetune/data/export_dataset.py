"""Export stratified fine-tuning JSONL datasets from MBI state.sqlite using MBI's live local-ft prompt."""

from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

MBI_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from mbi.adapters.analysis.prompts import load_and_render_local_ft_prompt  # noqa: E402
from mbi.application.stages import canonical_message_json  # noqa: E402
from mbi.configuration.loader import load_profile_config  # noqa: E402
from mbi.domain.models import AnalysisPolicy, Message  # noqa: E402

CVE_RE = re.compile(r"CVE-\d{4}-\d{4,7}", re.IGNORECASE)


def _format_user_payload(message: Message) -> str:
    """Format user message in the compact v2 fine-tuning layout."""
    return f"Message ID: {message.id}\n{message.text}"


def _build_sparse_target(mid: int, disp: str, feats: dict[str, Any]) -> str:
    if disp != "matched":
        code = "D" if disp == "duplicate" else "E"
        return json.dumps({"a": [{"id": mid, "d": code}]}, ensure_ascii=False, separators=(",", ":"))

    obj: dict[str, Any] = {
        "id": mid,
        "d": "M",
        "r": [str(x).strip() for x in (feats.get("matched_rule_ids") or []) if str(x).strip()],
    }
    tags = [str(x).strip().casefold() for x in (feats.get("tags") or []) if str(x).strip()]
    if tags:
        obj["g"] = tags
    summary = str(feats.get("summary") or "").strip()
    if summary:
        obj["s"] = summary
    for out_key, feat_key in (
        ("c", "identifiers"),
        ("p", "vendors_products"),
        ("m", "malware"),
        ("t", "actors"),
        ("v", "victims"),
    ):
        vals = [str(x).strip() for x in (feats.get(feat_key) or []) if str(x).strip()]
        if vals:
            obj[out_key] = vals

    ibr = feats.get("identity_by_rule") or {}
    if isinstance(ibr, dict):
        for rule_fields in ibr.values():
            if not isinstance(rule_fields, dict):
                continue
            rc = str(rule_fields.get("release_cycle") or "").strip()
            adv = str(rule_fields.get("advisory_id") or "").strip()
            if rc and "rc" not in obj:
                obj["rc"] = rc
            if adv and "adv" not in obj:
                obj["adv"] = adv
    return json.dumps({"a": [obj]}, ensure_ascii=False, separators=(",", ":"))


def _stratified_split(records: list[dict[str, Any]], test_count: int, seed: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rng = random.Random(seed)
    pos = [r for r in records if r["meta"]["gt_disposition"] == "matched"]
    neg = [r for r in records if r["meta"]["gt_disposition"] != "matched"]

    n_test_pos = min(len(pos), test_count // 2)
    n_test_neg = min(len(neg), test_count - n_test_pos)

    by_rule: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in pos:
        primary = r["meta"]["gt_rules"][0] if r["meta"]["gt_rules"] else "none"
        by_rule[primary].append(r)

    allocs: dict[str, int] = {}
    fracs: list[tuple[float, str]] = []
    for rl, grp in sorted(by_rule.items()):
        rng.shuffle(grp)
        exact = len(grp) * n_test_pos / len(pos) if pos else 0.0
        base = min(len(grp) - 1 if len(grp) >= 2 else 0, int(exact))
        allocs[rl] = base
        fracs.append((exact - base, rl))

    rem = n_test_pos - sum(allocs.values())
    for _frac, rl in sorted(fracs, reverse=True):
        if rem <= 0:
            break
        if allocs[rl] < len(by_rule[rl]) - 1:
            allocs[rl] += 1
            rem -= 1

    test_pos: list[dict[str, Any]] = []
    train_pos: list[dict[str, Any]] = []
    for rl, grp in sorted(by_rule.items()):
        k = allocs[rl]
        test_pos.extend(grp[:k])
        train_pos.extend(grp[k:])

    rng.shuffle(neg)
    test_set = test_pos + neg[:n_test_neg]
    train_set = train_pos + neg[n_test_neg:]
    rng.shuffle(test_set)
    rng.shuffle(train_set)
    return train_set, test_set


def main() -> None:
    p = argparse.ArgumentParser(description="Export MBI fine-tuning dataset from state.sqlite")
    p.add_argument("--profile", default="mti")
    p.add_argument("--out-dir", default=str(MBI_ROOT / "data/finetune"))
    p.add_argument("--test-size", type=int, default=80)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    from datetime import datetime

    profile_dir = MBI_ROOT / "config" / "profiles" / args.profile
    db_path = MBI_ROOT / "data" / args.profile / "state.sqlite"
    dummy_env = {
        "MTI_API_ID": "1",
        "MTI_API_HASH": "x",
        "MTI_SOURCE_CHANNEL": "x",
        "MTI_SOURCE_SESSION": "x",
        "MTI_BOT_TOKEN": "x",
        "MTI_DESTINATION_CHAT": "1",
        "OPENAI_API_KEY": "x",
        "OPENAI_BASE_URL": "http://127.0.0.1:8080/v1",
    }
    cfg = load_profile_config(profile_dir, dummy_env)
    policy = AnalysisPolicy(
        rules_hash="ft_export",
        rules=cfg.rules.rules,
        catalogs=cfg.rules.catalogs,
        schema_directory=str((MBI_ROOT / "mbi/schemas").resolve()),
    ).projection()
    system_prompt = load_and_render_local_ft_prompt(MBI_ROOT / "mbi/prompts", policy)

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT r.message_id, r.canonical_url, r.published_at, r.raw_text,
               o.decision, o.features_json
        FROM raw_messages r
        JOIN observations o ON r.message_id = o.message_id
        WHERE r.raw_text IS NOT NULL AND LENGTH(TRIM(r.raw_text)) > 0
        ORDER BY r.message_id ASC
        """
    ).fetchall()
    conn.close()

    records: list[dict[str, Any]] = []
    skipped = Counter()
    for r in rows:
        dec = str(r["decision"])
        if dec == "uncertain":
            skipped["uncertain"] += 1
            continue
        feats = json.loads(r["features_json"] or "{}")
        rules = [str(x).strip() for x in (feats.get("matched_rule_ids") or []) if str(x).strip()]
        summary = str(feats.get("summary") or "").strip()

        if dec in ("new_incident", "material_update", "duplicate", "duplicate_observation"):
            if not rules or not summary:
                skipped[f"{dec}_incomplete"] += 1
                continue
            disp = "matched"
        elif dec == "excluded":
            if rules:
                skipped["excluded_with_rules"] += 1
                continue
            disp = "excluded"
        else:
            skipped[f"other_{dec}"] += 1
            continue

        msg = Message(
            id=int(r["message_id"]),
            timestamp=datetime.fromisoformat(str(r["published_at"]).replace("Z", "+00:00")),
            text=str(r["raw_text"]),
            url=r["canonical_url"],
            media_type=None,
            reply_to_id=None,
            forwarded_from=None,
        )
        records.append(
            {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": _format_user_payload(msg)},
                    {"role": "assistant", "content": _build_sparse_target(msg.id, disp, feats)},
                ],
                "meta": {
                    "message_id": msg.id,
                    "gt_decision": dec,
                    "gt_disposition": disp,
                    "gt_rules": rules,
                    "gt_cves": sorted(
                        set(CVE_RE.findall(msg.text.upper()))
                        | {str(x).upper() for x in (feats.get("identifiers") or []) if CVE_RE.search(str(x))}
                    ),
                },
            }
        )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "system_prompt.txt").write_text(system_prompt, encoding="utf-8")

    train_items, test_items = _stratified_split(records, args.test_size, args.seed)
    for fname, subset in (("train.jsonl", train_items), ("test.jsonl", test_items)):
        with (out_dir / fname).open("w", encoding="utf-8") as fh:
            for item in subset:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    print(f"Exported train={len(train_items)}, test={len(test_items)} (skipped={dict(skipped)}) -> {out_dir}")


if __name__ == "__main__":
    main()
