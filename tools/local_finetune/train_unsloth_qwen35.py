"""Train a specialized Qwen3.5 MBI extractor with Unsloth and export a Q4_K_M GGUF."""

from __future__ import annotations

import argparse
import gc
import importlib.util
import inspect
import json
import math
import random
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any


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
        "--batch_size",
        type=int,
        default=0,
        help="Per-device train batch size (0 = auto by GPU VRAM: >=20GB->8, >=12GB->4, else 2).",
    )
    p.add_argument(
        "--grad_accum",
        type=int,
        default=0,
        help="Gradient accumulation steps (0 = auto targeting effective batch 16 on >=20GB or 8).",
    )
    p.add_argument("--lora_r", type=int, default=16)
    p.add_argument("--lora_alpha", type=int, default=32)
    p.add_argument(
        "--val_ratio",
        type=float,
        default=0.05,
        help="Stratified internal holdout fraction for best-checkpoint selection (0 = disable).",
    )
    p.add_argument(
        "--save_steps",
        type=int,
        default=200,
        help="Lưu checkpoint mỗi N step để Colab thu hồi VM vẫn resume được (0 = tắt).",
    )
    p.add_argument(
        "--init_lora",
        default="",
        help="Path to a previous LoRA adapter directory or .tar.gz archive to continue fine-tuning from.",
    )
    p.add_argument(
        "--lora_out",
        default="",
        help="Optional output path for the best LoRA .tar.gz archive (default: <out_dir>/<out_name>-lora.tar.gz).",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Chỉ dùng N dòng đầu để smoke-test đường train+export trước khi chạy full.",
    )
    return p.parse_args()


def _auto_batch_plan(vram_gb: float, batch_size: int, grad_accum: int) -> tuple[int, int]:
    """Select per-device batch size and gradient accumulation from GPU VRAM."""
    if batch_size > 0:
        bs = batch_size
    elif vram_gb >= 20.0:
        bs = 8
    elif vram_gb >= 12.0:
        bs = 4
    else:
        bs = 2

    if grad_accum > 0:
        ga = grad_accum
    else:
        target_effective = 16 if vram_gb >= 20.0 else 8
        ga = max(1, math.ceil(target_effective / bs))
    return bs, ga


def _row_disposition(row: dict[str, Any]) -> str:
    messages = row.get("messages") or []
    if len(messages) >= 3:
        try:
            payload = json.loads(str(messages[2].get("content", "")))
            items = payload.get("a")
            if isinstance(items, list) and items and isinstance(items[0], dict):
                return "M" if str(items[0].get("d", "")).upper() == "M" else "E"
        except (TypeError, json.JSONDecodeError):
            pass
    return "E"


def _split_train_val(
    rows: list[dict[str, Any]], val_ratio: float, seed: int = 42
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Create a stratified internal holdout split when dataset is large enough."""
    if val_ratio <= 0.0 or val_ratio >= 0.5 or len(rows) < 40:
        return list(rows), []

    rng = random.Random(seed)
    matched = [r for r in rows if _row_disposition(r) == "M"]
    excluded = [r for r in rows if _row_disposition(r) != "M"]
    rng.shuffle(matched)
    rng.shuffle(excluded)

    n_val_m = round(len(matched) * val_ratio)
    n_val_e = round(len(excluded) * val_ratio)
    if (n_val_m + n_val_e) < 5:
        return list(rows), []

    val_rows = matched[:n_val_m] + excluded[:n_val_e]
    train_rows = matched[n_val_m:] + excluded[n_val_e:]
    rng.shuffle(train_rows)
    rng.shuffle(val_rows)
    return train_rows, val_rows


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


def _find_exported_gguf(work_dir: Path, out_name: str, cwd: Path | None = None) -> Path | None:
    """Locate the Q4_K_M GGUF produced for ``out_name``, ignoring unrelated directories."""
    base_cwd = cwd if cwd is not None else Path(".")
    cands: list[Path] = []
    for search_root in (work_dir, Path(f"{work_dir}_gguf")):
        if search_root.is_dir():
            cands.extend(search_root.glob("**/*.gguf"))
    if base_cwd.is_dir():
        cands.extend(base_cwd.glob("*.gguf"))

    q4_cands = [p for p in cands if p.is_file() and "q4_k_m" in p.name.lower()]
    if not q4_cands:
        return None
    return max(q4_cands, key=lambda p: p.stat().st_size)


def _verify_response_masking(labels: list[int], split_name: str) -> None:
    total = len(labels)
    masked = sum(1 for tok in labels if tok == -100)
    trained = total - masked
    print(f"[MASK] {split_name}_row0: total={total}, masked={masked}, trained={trained}", flush=True)
    if masked <= 0 or trained <= 0:
        raise RuntimeError(
            f"Response masking failed on {split_name}_row0 (masked={masked}, trained={trained})"
        )


def _prepare_lora_dir(init_lora: str, extract_root: Path) -> Path:
    """Resolve a LoRA adapter directory or unpack a ``.tar.gz`` archive cleanly."""
    src = Path(init_lora)
    if not src.exists():
        raise FileNotFoundError(f"Initial LoRA path does not exist: {src}")
    if src.is_dir():
        if not (src / "adapter_config.json").is_file():
            raise ValueError(f"Directory does not contain adapter_config.json: {src}")
        return src

    if src.is_file():
        shutil.rmtree(extract_root, ignore_errors=True)
        extract_root.mkdir(parents=True, exist_ok=True)
        with tarfile.open(src, "r:*") as tar:
            try:
                tar.extractall(extract_root, filter="data")
            except TypeError:  # Python < 3.12 has no extraction filter
                tar.extractall(extract_root)
        if (extract_root / "adapter_config.json").is_file():
            return extract_root
        configs = sorted(extract_root.glob("**/adapter_config.json"))
        if not configs:
            raise ValueError(f"Archive does not contain adapter_config.json: {src}")
        return configs[0].parent

    raise ValueError(f"Unsupported initial LoRA path: {src}")


def _save_best_lora_archive(
    model: Any,
    tokenizer: Any,
    out_dir: Path,
    out_name: str,
    trainer_state: Any | None = None,
    lora_out: str = "",
) -> Path:
    """Save the active (best) LoRA adapter, tokenizer, and metadata into a ``.tar.gz`` archive."""
    out_dir.mkdir(parents=True, exist_ok=True)
    archive_path = Path(lora_out) if lora_out else out_dir / f"{out_name}-lora.tar.gz"
    archive_path.parent.mkdir(parents=True, exist_ok=True)

    stage_dir = out_dir / f".stage_lora_{out_name}"
    shutil.rmtree(stage_dir, ignore_errors=True)
    stage_dir.mkdir(parents=True, exist_ok=True)
    try:
        model.save_pretrained(str(stage_dir))
        tokenizer.save_pretrained(str(stage_dir))
        meta = {
            "out_name": out_name,
            "best_model_checkpoint": getattr(trainer_state, "best_model_checkpoint", None),
            "best_metric": getattr(trainer_state, "best_metric", None),
            "global_step": getattr(trainer_state, "global_step", None),
        }
        (stage_dir / "lora_meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        with tarfile.open(archive_path, "w:gz") as tar:
            tar.add(stage_dir, arcname=out_name)
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)
    return archive_path


def _load_model_and_lora(
    args: argparse.Namespace, fast_language_model_cls: Any, torch_mod: Any
) -> tuple[Any, Any]:
    """Load base model and attach either an existing LoRA adapter or a fresh one."""
    try:
        model, tokenizer = fast_language_model_cls.from_pretrained(
            model_name=args.model_id,
            max_seq_length=args.max_seq_length,
            dtype=None,
            load_in_4bit=False,
        )
    except torch_mod.cuda.OutOfMemoryError:
        gc.collect()
        torch_mod.cuda.empty_cache()
        model, tokenizer = fast_language_model_cls.from_pretrained(
            model_name=args.model_id,
            max_seq_length=args.max_seq_length,
            dtype=None,
            load_in_4bit=True,
        )

    if args.init_lora:
        from peft import PeftModel

        lora_dir = _prepare_lora_dir(args.init_lora, Path(f"/content/init_lora_{args.out_name}"))
        model = PeftModel.from_pretrained(model, str(lora_dir), is_trainable=True)
        try:
            fast_language_model_cls.for_training(model, use_gradient_checkpointing="unsloth")
        except TypeError:
            fast_language_model_cls.for_training(model)
        trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
        if trainable <= 0:
            raise RuntimeError(f"Loaded LoRA adapter has no trainable parameters: {lora_dir}")
        print(f"[LORA] initialized from {lora_dir} (trainable_params={trainable})", flush=True)
        return model, tokenizer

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

    model = fast_language_model_cls.get_peft_model(
        model,
        r=args.lora_r,
        target_modules=target_modules,
        lora_alpha=args.lora_alpha,
        lora_dropout=0,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=42,
    )
    return model, tokenizer


def _export_gguf(
    model: Any, tokenizer: Any, work_dir: Path, out_dir: Path, out_name: str
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    final_gguf = out_dir / f"{out_name}-q4_k_m.gguf"
    if final_gguf.exists():
        final_gguf.unlink()

    try:
        model.save_pretrained_gguf(str(work_dir), tokenizer, quantization_method="q4_k_m")
        matched = _find_exported_gguf(work_dir, out_name)
        if matched is not None:
            shutil.copy2(matched, final_gguf)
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


def _build_sft_config(
    *,
    sft_config_cls: Any,
    args: argparse.Namespace,
    train_len: int,
    has_eval: bool,
    per_device_bs: int,
    grad_accum: int,
    optim_name: str,
    bf16_supported: bool,
) -> tuple[Any, dict[str, Any]]:
    sft_sig = inspect.signature(sft_config_cls.__init__).parameters
    cfg_kwargs: dict[str, Any] = {
        "per_device_train_batch_size": per_device_bs,
        "gradient_accumulation_steps": grad_accum,
        "num_train_epochs": args.epochs,
        "learning_rate": args.lr,
        "lr_scheduler_type": "cosine",
        "warmup_ratio": 0.1,
        "weight_decay": 0.01,
        "max_grad_norm": 1.0,
        "optim": optim_name,
        "fp16": not bf16_supported,
        "bf16": bf16_supported,
        "group_by_length": True,
        "packing": False,
        "dataloader_num_workers": 2,
        "logging_steps": 10,
        "save_strategy": "steps" if args.save_steps > 0 else "no",
        "save_steps": max(1, args.save_steps),
        "save_total_limit": 2,
        "output_dir": f"/content/outputs_{args.out_name}",
        "seed": 42,
        "report_to": "none",
    }
    if has_eval:
        eval_key = "eval_strategy" if "eval_strategy" in sft_sig else "evaluation_strategy"
        cfg_kwargs[eval_key] = "steps"
        cfg_kwargs["eval_steps"] = max(1, args.save_steps)
        cfg_kwargs["per_device_eval_batch_size"] = per_device_bs
        cfg_kwargs["eval_accumulation_steps"] = 4
        cfg_kwargs["load_best_model_at_end"] = True
        cfg_kwargs["metric_for_best_model"] = "eval_loss"
        cfg_kwargs["greater_is_better"] = False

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
        steps_per_epoch = max(1, math.ceil(train_len / max(1, per_device_bs) / max(1, grad_accum)))
        total_steps = max(1, steps_per_epoch * int(cfg_kwargs["num_train_epochs"]))
        cfg_kwargs["warmup_steps"] = max(1, int(ratio * total_steps))
        print(
            f"[CFG] warmup_ratio {ratio} -> warmup_steps {cfg_kwargs['warmup_steps']}/{total_steps}",
            flush=True,
        )

    dropped = sorted(key for key in cfg_kwargs if key not in sft_sig)
    for key in dropped:
        cfg_kwargs.pop(key)
    if dropped:
        print(f"[CFG] dropped kwargs unsupported by this trl/transformers: {dropped}", flush=True)
    return sft_config_cls(**cfg_kwargs), cfg_kwargs


def main() -> None:
    args = parse_args()
    # Unsloth must be imported before torch/datasets/trl for full kernel patches.
    from unsloth import FastLanguageModel  # noqa: I001
    from unsloth.chat_templates import train_on_responses_only  # noqa: I001
    import torch  # noqa: I001
    from datasets import Dataset  # noqa: I001
    from trl import SFTConfig, SFTTrainer  # noqa: I001

    rows: list[dict[str, Any]] = [
        json.loads(line)
        for line in Path(args.train_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.limit is not None:
        rows = rows[: args.limit]
    print(f"[DATA] {len(rows)} rows from {args.train_file}", flush=True)

    vram_gb = (
        round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1)
        if torch.cuda.is_available()
        else 0.0
    )
    per_device_bs, grad_accum = _auto_batch_plan(vram_gb, args.batch_size, args.grad_accum)
    print(
        f"[HW] vram={vram_gb}GB -> per_device_bs={per_device_bs}, grad_accum={grad_accum} "
        f"(effective_bs={per_device_bs * grad_accum})",
        flush=True,
    )

    model, tokenizer = _load_model_and_lora(args, FastLanguageModel, torch)

    def _render(row: dict[str, Any]) -> dict[str, str]:
        try:
            txt = tokenizer.apply_chat_template(
                row["messages"], tokenize=False, add_generation_prompt=False, enable_thinking=False
            )
        except TypeError:
            txt = tokenizer.apply_chat_template(
                row["messages"], tokenize=False, add_generation_prompt=False
            )
        return {"text": str(txt)}

    train_rows, val_rows = _split_train_val(rows, args.val_ratio, seed=42)
    train_ds = Dataset.from_list([_render(r) for r in train_rows])
    val_ds = Dataset.from_list([_render(r) for r in val_rows]) if val_rows else None
    print(f"[SPLIT] train={len(train_rows)}, internal_val={len(val_rows)}", flush=True)

    inst_part, resp_part = _detect_response_markers(train_ds[0]["text"])
    has_eval = val_ds is not None and args.save_steps > 0
    has_bnb = importlib.util.find_spec("bitsandbytes") is not None
    optim_name = "adamw_8bit" if has_bnb else ("adamw_torch_fused" if torch.cuda.is_available() else "adamw_torch")
    sft_args, cfg_kwargs = _build_sft_config(
        sft_config_cls=SFTConfig,
        args=args,
        train_len=len(train_ds),
        has_eval=has_eval,
        per_device_bs=per_device_bs,
        grad_accum=grad_accum,
        optim_name=optim_name,
        bf16_supported=torch.cuda.is_bf16_supported(),
    )

    trainer_sig = inspect.signature(SFTTrainer.__init__).parameters
    trainer_kwargs: dict[str, Any] = {
        "model": model,
        "train_dataset": train_ds,
        "args": sft_args,
    }
    if val_ds is not None:
        trainer_kwargs["eval_dataset"] = val_ds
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
    _verify_response_masking(list(trainer.train_dataset[0]["labels"]), "train")
    if trainer.eval_dataset is not None and len(trainer.eval_dataset) > 0:
        _verify_response_masking(list(trainer.eval_dataset[0]["labels"]), "val")

    # Resume automatically when a previous attempt left checkpoints (Colab reclaims VMs).
    has_checkpoint = any(Path(cfg_kwargs["output_dir"]).glob("checkpoint-*"))
    if has_checkpoint:
        print(f"[TRAIN] resuming from checkpoints in {cfg_kwargs['output_dir']}", flush=True)
    trainer.train(resume_from_checkpoint=True if has_checkpoint else None)
    out_lora = _save_best_lora_archive(
        model,
        tokenizer,
        Path(args.out_dir),
        args.out_name,
        trainer_state=trainer.state,
        lora_out=args.lora_out,
    )
    print(f"Exported best LoRA -> {out_lora}", flush=True)
    out_gguf = _export_gguf(
        model, tokenizer, Path(f"/content/work_{args.out_name}"), Path(args.out_dir), args.out_name
    )
    print(f"Exported GGUF -> {out_gguf}", flush=True)


if __name__ == "__main__":
    main()
