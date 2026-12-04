"""Colab preflight: prove the fine-tuning path works before spending a full run.

Runs *on the Colab VM* (it needs the GPU and the Qwen tokenizer) and fails fast on
the four things that otherwise only surface at the very end of a long run:

1. environment: GPU present, package versions recorded (for pinning later);
2. dataset integrity: sha256 of the uploaded file matches the local one, row count,
   and the whole ``check_ft_dataset`` contract;
3. chat template: the rendered prompt really ends with an assistant turn that
   contains the sparse JSON (train/serve parity, ``enable_thinking=False``);
4. token budget: real tokenizer distribution vs ``--max-seq-length`` (truncation
   would silently cut the answer);
5. optional smoke training (``--smoke``) over ``--smoke-rows`` rows, which exercises
   train -> merge -> GGUF export end to end.

Typical use from the workstation:

    colab new -s mbi-x-ft --gpu T4
    colab install -s mbi-x-ft -r tools/finetune/requirements-finetune.txt
    colab upload -s mbi-x-ft data/x-mti-news/finetune/train_upload.jsonl /content/train.jsonl
    colab exec -s mbi-x-ft --timeout 1800 -f tools/finetune/colab/preflight_colab.py
    # rồi mới chạy train thật (không có --limit)
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as metadata
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

MBI_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

WATCHED_PACKAGES = (
    "unsloth",
    "unsloth_zoo",
    "trl",
    "transformers",
    "torch",
    "xformers",
    "datasets",
    "gguf",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _versions() -> dict[str, str]:
    out: dict[str, str] = {}
    for name in WATCHED_PACKAGES:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "MISSING"
    return out


def _gpu_info() -> dict[str, Any]:
    try:
        import torch
    except ImportError as exc:  # pragma: no cover - Colab always has torch
        return {"error": f"torch not importable: {exc}"}
    info: dict[str, Any] = {
        "cuda_available": torch.cuda.is_available(),
        "bf16_supported": torch.cuda.is_bf16_supported() if torch.cuda.is_available() else False,
    }
    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        info["device"] = props.name
        info["vram_gb"] = round(props.total_memory / 1e9, 1)
    return info


def _render_probe(dataset: Path, tokenizer_name: str) -> dict[str, Any]:
    """Render row 0 through the real chat template and assert the answer is trainable."""
    from transformers import AutoTokenizer

    first = json.loads(dataset.read_text(encoding="utf-8").splitlines()[0])
    messages = first["messages"]
    tokenizer = AutoTokenizer.from_pretrained(tokenizer_name)
    try:
        rendered = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=False, enable_thinking=False
        )
    except TypeError:
        rendered = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=False
        )
    answer = messages[2]["content"]
    assistant_at = rendered.rfind("<|im_start|>assistant")
    probe = {
        "assistant_marker_found": assistant_at != -1,
        "answer_present_after_marker": assistant_at != -1
        and answer[:40] in rendered[assistant_at:],
        "rendered_chars": len(rendered),
        "system_tokens": len(
            tokenizer(messages[0]["content"], add_special_tokens=False)["input_ids"]
        ),
        "answer_tokens": len(tokenizer(answer, add_special_tokens=False)["input_ids"]),
    }
    return probe


def _token_budget(dataset: Path, tokenizer_name: str) -> dict[str, Any]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check_ft_dataset import _read_rows, token_lengths  # reuse the same measurement

    report = _read_rows(dataset)
    lengths = token_lengths(report.rows, tokenizer_name)
    ordered = sorted(lengths)
    return {
        "rows": len(lengths),
        "p50": ordered[len(ordered) // 2],
        "p95": ordered[int(0.95 * (len(ordered) - 1))],
        "max": ordered[-1],
    }


def _smoke_train(args: argparse.Namespace) -> dict[str, Any]:
    command = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "train" / "train_unsloth_qwen35.py"),
        "--model_id",
        args.model_id,
        "--out_name",
        args.smoke_name,
        "--train_file",
        str(args.dataset),
        "--out_dir",
        "/content/smoke_gguf",
        "--epochs",
        "1",
        "--limit",
        str(args.smoke_rows),
        "--max_seq_length",
        str(args.max_seq_length),
    ]
    proc = subprocess.run(command, capture_output=True, text=True, timeout=args.smoke_timeout)
    exported = sorted(Path("/content/smoke_gguf").glob("*.gguf"))
    return {
        "returncode": proc.returncode,
        "exported": [{"path": str(p), "mb": round(p.stat().st_size / 1e6, 1)} for p in exported],
        "tail": (proc.stdout or "")[-1200:] if proc.returncode else "",
        "error": (proc.stderr or "")[-1200:] if proc.returncode else "",
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--dataset", type=Path, default=Path("/content/train.jsonl"))
    p.add_argument("--system-prompt", type=Path, default=None)
    p.add_argument("--model-id", default="unsloth/Qwen3.5-2B")
    p.add_argument("--max-seq-length", type=int, default=2560)
    p.add_argument("--sha256", default=None, help="expected sha256 of the uploaded dataset")
    p.add_argument("--smoke", action="store_true", help="also run a tiny train+export smoke test")
    p.add_argument("--smoke-rows", type=int, default=50)
    p.add_argument("--smoke-name", default="smoke-x-mti")
    p.add_argument("--smoke-timeout", type=int, default=2400)
    p.add_argument("--skip-token-budget", action="store_true")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report: dict[str, Any] = {
        "gpu": _gpu_info(),
        "versions": _versions(),
        "dataset": str(args.dataset),
        "ok": True,
    }

    if not args.dataset.is_file():
        report["ok"] = False
        report["error"] = f"dataset not found: {args.dataset}"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    digest = _sha256(args.dataset)
    report["sha256"] = digest
    if args.sha256 and digest != args.sha256:
        report["ok"] = False
        report["error"] = "sha256 mismatch with the local file"

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check_ft_dataset import check  # local module, not the MBI package

    train_report, _test_report, summary = check(
        args.dataset,
        system_prompt_file=args.system_prompt,
        max_seq_length=args.max_seq_length,
    )
    report["dataset_contract"] = summary
    if not train_report.ok:
        report["ok"] = False

    try:
        report["chat_template"] = _render_probe(args.dataset, args.model_id)
        if not report["chat_template"]["answer_present_after_marker"]:
            report["ok"] = False
    except Exception as exc:  # noqa: BLE001 - report, never crash the preflight
        report["chat_template"] = {"error": f"{type(exc).__name__}: {exc}"}
        report["ok"] = False

    if not args.skip_token_budget:
        try:
            budget = _token_budget(args.dataset, args.model_id)
            report["token_budget"] = budget
            if budget["max"] > args.max_seq_length:
                report["ok"] = False
                report["token_budget"]["over_budget"] = True
        except Exception as exc:  # noqa: BLE001
            report["token_budget"] = {"error": f"{type(exc).__name__}: {exc}"}
            report["ok"] = False

    if args.smoke:
        report["smoke"] = _smoke_train(args)
        if report["smoke"]["returncode"] != 0 or not report["smoke"]["exported"]:
            report["ok"] = False

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["ok"]:
        print("PREFLIGHT FAILED — không chạy full train", file=sys.stderr)
        return 1
    print("PREFLIGHT OK — sẵn sàng chạy full train", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
