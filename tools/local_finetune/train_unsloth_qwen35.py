"""Train a specialized Qwen3.5 MBI extractor with Unsloth and export a Q4_K_M GGUF."""

from __future__ import annotations

import argparse
import gc
import inspect
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--model_id", default="unsloth/Qwen3.5-4B")
    p.add_argument("--out_name", default="qwen35-4b-mbi-ft")
    p.add_argument("--train_file", default="/content/train.jsonl")
    p.add_argument("--out_dir", default="/content/gguf_out")
    p.add_argument("--epochs", type=int, default=4)
    p.add_argument("--lr", type=float, default=1.5e-4)
    p.add_argument("--max_seq_length", type=int, default=2560)
    p.add_argument(
        "--save_steps",
        type=int,
        default=200,
        help="Lưu checkpoint mỗi N step để Colab thu hồi VM vẫn resume được (0 = tắt).",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Chỉ dùng N dòng đầu để smoke-test đường train+export trước khi chạy full.",
    )
    return p.parse_args()


def _detect_response_markers(formatted_text: str) -> tuple[str, str]:
    inst = "<|im_start|>user\n"
    for cand in (
        "<|im_start|>assistant\n<think>\n\n</think>\n",
        "<|im_start|>assistant\n<think>\n</think>\n",
        "<|im_start|>assistant\n",
    ):
        if cand in formatted_text:
            return inst, cand
    raise RuntimeError("Could not detect assistant turn marker in rendered chat template.")


def _export_gguf(model, tokenizer, work_dir: Path, out_dir: Path, out_name: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    final_gguf = out_dir / f"{out_name}-q4_k_m.gguf"
    if final_gguf.exists():
        final_gguf.unlink()

    try:
        model.save_pretrained_gguf(str(work_dir), tokenizer, quantization_method="q4_k_m")
        cands = []
        for pat in ("**/*.gguf", "*.gguf"):
            cands.extend(Path(".").glob(pat))
            cands.extend(work_dir.glob(pat))
            cands.extend(Path(f"{work_dir}_gguf").glob(pat))
        q4_cands = [p for p in cands if p.is_file() and "q4_k_m" in p.name.lower()]
        if q4_cands:
            shutil.copy2(max(q4_cands, key=lambda p: p.stat().st_size), final_gguf)
            return final_gguf
    except Exception as exc:
        print(
            f"[GGUF] save_pretrained_gguf failed ({exc}); using llama.cpp fallback...", flush=True
        )

    merged_dir = Path(f"/content/merged16_{out_name}")
    shutil.rmtree(merged_dir, ignore_errors=True)
    model.save_pretrained_merged(str(merged_dir), tokenizer, save_method="merged_16bit")

    llama_dir = Path("/content/llama.cpp")
    if not llama_dir.exists():
        subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "https://github.com/ggml-org/llama.cpp",
                str(llama_dir),
            ],
            check=True,
        )
    quant_bin = llama_dir / "build/bin/llama-quantize"
    if not quant_bin.exists():
        subprocess.run(
            ["cmake", "-B", str(llama_dir / "build"), str(llama_dir), "-DGGML_CUDA=OFF"], check=True
        )
        subprocess.run(
            ["cmake", "--build", str(llama_dir / "build"), "--target", "llama-quantize", "-j", "8"],
            check=True,
        )

    f16_gguf = work_dir / f"{out_name}-f16.gguf"
    work_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable,
            str(llama_dir / "convert_hf_to_gguf.py"),
            str(merged_dir),
            "--outfile",
            str(f16_gguf),
            "--outtype",
            "f16",
        ],
        check=True,
    )
    subprocess.run([str(quant_bin), str(f16_gguf), str(final_gguf), "Q4_K_M"], check=True)
    f16_gguf.unlink(missing_ok=True)
    shutil.rmtree(merged_dir, ignore_errors=True)
    return final_gguf


def main() -> None:
    args = parse_args()
    import torch
    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastLanguageModel
    from unsloth.chat_templates import train_on_responses_only

    rows = [
        json.loads(line)
        for line in Path(args.train_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.limit is not None:
        rows = rows[: args.limit]
    print(f"[DATA] {len(rows)} rows from {args.train_file}", flush=True)
    try:
        model, tokenizer = FastLanguageModel.from_pretrained(
            model_name=args.model_id,
            max_seq_length=args.max_seq_length,
            dtype=None,
            load_in_4bit=False,
        )
    except torch.cuda.OutOfMemoryError:
        gc.collect()
        torch.cuda.empty_cache()
        model, tokenizer = FastLanguageModel.from_pretrained(
            model_name=args.model_id,
            max_seq_length=args.max_seq_length,
            dtype=None,
            load_in_4bit=True,
        )

    candidates = [
        "q_proj",
        "k_proj",
        "v_proj",
        "o_proj",
        "gate_proj",
        "up_proj",
        "down_proj",
        "in_proj_qkv",
        "in_proj_z",
        "in_proj_b",
        "in_proj_a",
        "out_proj",
    ]
    present = {name.rsplit(".", 1)[-1] for name, _ in model.named_modules()}
    target_modules = [m for m in candidates if m in present]

    model = FastLanguageModel.get_peft_model(
        model,
        r=16,
        target_modules=target_modules,
        lora_alpha=32,
        lora_dropout=0,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=42,
    )

    def _render(row: dict) -> dict:
        try:
            txt = tokenizer.apply_chat_template(
                row["messages"], tokenize=False, add_generation_prompt=False, enable_thinking=False
            )
        except TypeError:
            txt = tokenizer.apply_chat_template(
                row["messages"], tokenize=False, add_generation_prompt=False
            )
        return {"text": txt}

    ds = Dataset.from_list([_render(r) for r in rows])
    inst_part, resp_part = _detect_response_markers(ds[0]["text"])

    sft_sig = inspect.signature(SFTConfig.__init__).parameters
    cfg_kwargs: dict = {
        "per_device_train_batch_size": 1,
        "gradient_accumulation_steps": 8,
        "num_train_epochs": args.epochs,
        "learning_rate": args.lr,
        "lr_scheduler_type": "cosine",
        "warmup_ratio": 0.1,
        "weight_decay": 0.01,
        "fp16": not torch.cuda.is_bf16_supported(),
        "bf16": torch.cuda.is_bf16_supported(),
        "logging_steps": 10,
        "save_strategy": "steps" if args.save_steps > 0 else "no",
        "save_steps": max(1, args.save_steps),
        "save_total_limit": 2,
        "output_dir": f"/content/outputs_{args.out_name}",
        "seed": 42,
        "report_to": "none",
    }
    if "dataset_text_field" in sft_sig:
        cfg_kwargs["dataset_text_field"] = "text"
    if "max_length" in sft_sig:
        cfg_kwargs["max_length"] = args.max_seq_length
    elif "max_seq_length" in sft_sig:
        cfg_kwargs["max_seq_length"] = args.max_seq_length

    # `warmup_ratio` was dropped from TrainingArguments (transformers 5.x / trl 1.15);
    # derive an equivalent `warmup_steps` from the estimated optimizer step count.
    if "warmup_ratio" not in sft_sig and "warmup_steps" in sft_sig:
        ratio = float(cfg_kwargs.pop("warmup_ratio", 0.1))
        steps_per_epoch = max(
            1,
            math.ceil(
                len(ds)
                / max(1, int(cfg_kwargs["per_device_train_batch_size"]))
                / max(1, int(cfg_kwargs["gradient_accumulation_steps"]))
            ),
        )
        total_steps = max(1, steps_per_epoch * int(cfg_kwargs["num_train_epochs"]))
        cfg_kwargs["warmup_steps"] = max(1, int(ratio * total_steps))
        print(
            f"[CFG] warmup_ratio {ratio} -> warmup_steps {cfg_kwargs['warmup_steps']}/{total_steps}"
        )

    dropped = sorted(key for key in cfg_kwargs if key not in sft_sig)
    for key in dropped:
        cfg_kwargs.pop(key)
    if dropped:
        print(f"[CFG] dropped kwargs unsupported by this trl/transformers: {dropped}", flush=True)

    trainer_sig = inspect.signature(SFTTrainer.__init__).parameters
    trainer_kwargs: dict = {"model": model, "train_dataset": ds, "args": SFTConfig(**cfg_kwargs)}
    if "processing_class" in trainer_sig:
        trainer_kwargs["processing_class"] = tokenizer
    else:
        trainer_kwargs["tokenizer"] = tokenizer
    if "dataset_text_field" in trainer_sig:
        trainer_kwargs["dataset_text_field"] = "text"
    if "max_seq_length" in trainer_sig:
        trainer_kwargs["max_seq_length"] = args.max_seq_length

    trainer = train_on_responses_only(
        SFTTrainer(**trainer_kwargs), instruction_part=inst_part, response_part=resp_part
    )
    # Resume automatically when a previous attempt left checkpoints (Colab reclaims VMs).
    has_checkpoint = any(Path(cfg_kwargs["output_dir"]).glob("checkpoint-*"))
    if has_checkpoint:
        print(f"[TRAIN] resuming from checkpoints in {cfg_kwargs['output_dir']}", flush=True)
    trainer.train(resume_from_checkpoint=True if has_checkpoint else None)
    out_gguf = _export_gguf(
        model, tokenizer, Path(f"/content/work_{args.out_name}"), Path(args.out_dir), args.out_name
    )
    print(f"Exported GGUF -> {out_gguf}", flush=True)


if __name__ == "__main__":
    main()
