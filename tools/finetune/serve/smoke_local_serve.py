#!/usr/bin/env python3
"""Smoke-test the deployed local model through MBI's own serving path.

Unlike ``eval_local_ft.py`` (which talks raw HTTP and uses the frozen training
system prompt), this tool proves *deployment* works end to end:

1. loads the real ``x-mti-news`` profile bundle (rules v2 + prompt file),
2. renders the ``extract`` system prompt exactly as the pipeline does at run time,
3. verifies that prompt matches the prompt the model was trained with,
4. sends the request through ``OpenAIClientWrapper`` (the adapter used in production),
5. decodes the answer with ``expand_sparse_extraction`` (serving-time decoder).

Usage:
    python tools/finetune/serve/smoke_local_serve.py \
        --base-url http://127.0.0.1:18080/v1 --model qwen35-2b-xmti-v2-ft
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Mapping
from pathlib import Path

MBI_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from mbi.adapters.analysis.openai_client import OpenAIClientWrapper  # noqa: E402
from mbi.adapters.analysis.prompts import load_and_render_local_ft_prompt  # noqa: E402
from mbi.adapters.analysis.sparse_codec import expand_sparse_extraction  # noqa: E402
from mbi.composition.application import _analysis_policy  # noqa: E402
from mbi.configuration.loader import load_profile_config  # noqa: E402

PROFILE = "x-mti-news"
TEST_FILE = MBI_ROOT / "data/x-mti-news/finetune/test.jsonl"
TRAIN_PROMPT = MBI_ROOT / "data/x-mti-news/finetune/system_prompt.txt"

_ENV = {
    "MTI_API_ID": "1",
    "MTI_API_HASH": "hash",
    "MTI_BOT_TOKEN": "bot",
    "MTI_SOURCE_SESSION": "data/mti/telegram.session",
    "MTI_SOURCE_CHANNEL": "mti_chan",
    "MTI_DESTINATION_CHAT": "1001",
    "X_MTI_NEWS_SOURCE_SESSION": "data/x-mti-news/telegram.session",
    "X_MTI_NEWS_SOURCE_CHANNEL": "x_chan",
    "X_MTI_NEWS_DESTINATION_CHAT": "1002",
    "OPENAI_API_KEY": "sk-local",
}


def serving_system_prompt() -> str:
    """Render the prompt the pipeline really sends for a sparse fine-tuned model.

    ``mbi.adapters.analysis.api`` uses ``load_and_render_local_ft_prompt`` (with
    ``policy.projection()``) whenever a model has ``prompt_profile =
    "mbi_finetuned_sparse"`` -- not the standard ``extract.md`` prompt.
    """
    config = load_profile_config(MBI_ROOT / "config/profiles" / PROFILE, _ENV)
    policy = _analysis_policy(config, config.metadata)
    return load_and_render_local_ft_prompt(MBI_ROOT / "mbi/prompts", policy.projection())


async def _call(
    base_url: str, model: str, system_prompt: str, user: str
) -> tuple[str, dict[str, int]]:
    client = OpenAIClientWrapper(base_url=base_url, api_key="sk-local", timeout=180.0)
    try:
        return await client.chat_completion(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user},
            ],
            temperature=0.0,
            max_tokens=512,
        )
    finally:
        await client.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18080/v1")
    parser.add_argument("--model", default="qwen35-2b-xmti-v3-ft")
    parser.add_argument("--samples", type=int, default=3)
    args = parser.parse_args(argv)

    system_prompt = serving_system_prompt()
    trained = TRAIN_PROMPT.read_text(encoding="utf-8").strip()
    parity = system_prompt.strip() == trained
    print(
        json.dumps(
            {
                "serving_prompt_chars": len(system_prompt),
                "trained_prompt_chars": len(trained),
                "train_serve_prompt_identical": parity,
            },
            ensure_ascii=False,
        )
    )
    if not parity:
        print("CẢNH BÁO: prompt phục vụ khác prompt huấn luyện — Train–Serve Skew!", file=sys.stderr)

    samples = []
    with TEST_FILE.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                samples.append(json.loads(line))
            if len(samples) >= max(1, args.samples):
                break

    results = []
    failed = 0
    for rec in samples:
        mid = int(rec["meta"]["message_id"])
        user = rec["messages"][1]["content"]
        content, usage = asyncio.run(_call(args.base_url, args.model, system_prompt, user))
        entry: dict[str, object] = {"message_id": mid, "raw": content[:200], "usage": usage}
        try:
            parsed = json.loads(content[content.find("{") : content.rfind("}") + 1])
            expanded = expand_sparse_extraction(parsed, expected_ids={mid})
            entry["schema_valid"] = True
            accounts = expanded.get("accounts")
            account: Mapping[str, object] = (
                accounts[0] if isinstance(accounts, list) and accounts else {}
            )
            entry["disposition"] = account.get("disposition")
            entry["rules"] = account.get("matched_rule_ids")
            observation = account.get("observation") or {}
            if isinstance(observation, Mapping):
                entry["summary"] = str(observation.get("summary") or "")[:120]
        except Exception as exc:  # noqa: BLE001 - smoke test reports any failure
            failed += 1
            entry["schema_valid"] = False
            entry["error"] = f"{type(exc).__name__}: {exc}"
        results.append(entry)

    print(json.dumps({"model": args.model, "results": results}, ensure_ascii=False, indent=2))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
