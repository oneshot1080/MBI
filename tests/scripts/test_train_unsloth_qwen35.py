from __future__ import annotations

import json
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tools.finetune.train.train_unsloth_qwen35 import (
    _auto_batch_plan,
    _detect_response_markers,
    _find_exported_gguf,
    _prepare_lora_dir,
    _save_best_lora_archive,
    _split_train_val,
    _verify_response_masking,
)


def _row(mid: int, d: str) -> dict[str, Any]:
    return {
        "messages": [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": f"Message ID: {mid}\ntext"},
            {"role": "assistant", "content": json.dumps({"a": [{"id": mid, "d": d}]})},
        ]
    }


def test_auto_batch_plan_scales_by_vram_and_respects_overrides() -> None:
    assert _auto_batch_plan(23.9, 0, 0) == (8, 2)  # L4
    assert _auto_batch_plan(15.8, 0, 0) == (4, 2)  # T4
    assert _auto_batch_plan(8.0, 0, 0) == (2, 4)   # smaller GPU
    assert _auto_batch_plan(15.8, 2, 0) == (2, 4)  # manual bs override
    assert _auto_batch_plan(15.8, 2, 3) == (2, 3)  # manual bs + ga override


def test_split_train_val_is_stratified_and_skips_tiny_runs() -> None:
    tiny = [_row(i, "M" if i % 2 else "E") for i in range(30)]
    tr_tiny, val_tiny = _split_train_val(tiny, 0.05)
    assert len(tr_tiny) == 30 and val_tiny == []

    rows = [_row(i, "M" if i < 70 else "E") for i in range(100)]
    tr, val = _split_train_val(rows, 0.1, seed=42)
    assert len(tr) + len(val) == 100
    assert len(val) == 10
    # 70/30 stratified -> 7 M and 3 E
    assert sum(1 for r in val if '"d": "M"' in r["messages"][2]["content"]) == 7
    tr_ids = {r["messages"][1]["content"] for r in tr}
    val_ids = {r["messages"][1]["content"] for r in val}
    assert not (tr_ids & val_ids)


def test_detect_response_markers_and_mask_check() -> None:
    inst, resp = _detect_response_markers(
        "<|im_start|>user\nhi<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n{\"a\":[]}"
    )
    assert inst == "<|im_start|>user\n"
    assert resp == "<|im_start|>assistant\n<think>\n\n</think>\n"
    _verify_response_masking([-100, -100, 12, 34], "train")


def test_find_exported_gguf_ignores_unrelated_subdirs(tmp_path: Path) -> None:
    stale_dir = tmp_path / "smoke_gguf"
    stale_dir.mkdir()
    stale = stale_dir / "old-q4_k_m.gguf"
    stale.write_bytes(b"x" * 2048)

    work_dir = tmp_path / "work_qwen35-2b-xmti-v3-ft"
    work_dir.mkdir()
    assert _find_exported_gguf(work_dir, "qwen35-2b-xmti-v3-ft", cwd=tmp_path) is None

    fresh = work_dir / "model-Q4_K_M.gguf"
    fresh.write_bytes(b"x" * 1024)
    assert _find_exported_gguf(work_dir, "qwen35-2b-xmti-v3-ft", cwd=tmp_path) == fresh


def test_save_best_lora_archive_and_prepare_lora_dir(tmp_path: Path) -> None:
    class _FakeModel:
        def save_pretrained(self, out_dir: str) -> None:
            p = Path(out_dir)
            (p / "adapter_config.json").write_text('{"r": 16}', encoding="utf-8")
            (p / "adapter_model.safetensors").write_bytes(b"weights")

    class _FakeTokenizer:
        def save_pretrained(self, out_dir: str) -> None:
            (Path(out_dir) / "tokenizer_config.json").write_text("{}", encoding="utf-8")

    out_dir = tmp_path / "gguf_out"
    state = SimpleNamespace(
        best_model_checkpoint="/content/outputs/checkpoint-900",
        best_metric=0.142,
        global_step=1284,
    )
    archive = _save_best_lora_archive(
        _FakeModel(),
        _FakeTokenizer(),
        out_dir,
        "qwen35-2b-xmti-v3-ft",
        trainer_state=state,
    )
    assert archive == out_dir / "qwen35-2b-xmti-v3-ft-lora.tar.gz"
    assert archive.is_file()
    assert not (out_dir / ".stage_lora_qwen35-2b-xmti-v3-ft").exists()

    with tarfile.open(archive, "r:gz") as tar:
        names = set(tar.getnames())
    assert "qwen35-2b-xmti-v3-ft/adapter_config.json" in names
    assert "qwen35-2b-xmti-v3-ft/adapter_model.safetensors" in names
    assert "qwen35-2b-xmti-v3-ft/tokenizer_config.json" in names
    assert "qwen35-2b-xmti-v3-ft/lora_meta.json" in names

    # Archive extraction path
    extracted_dir = _prepare_lora_dir(str(archive), tmp_path / "unpacked")
    assert (extracted_dir / "adapter_config.json").is_file()
    meta = json.loads((extracted_dir / "lora_meta.json").read_text(encoding="utf-8"))
    assert meta["best_model_checkpoint"] == "/content/outputs/checkpoint-900"
    assert meta["best_metric"] == 0.142
    assert meta["global_step"] == 1284

    # Direct directory path
    assert _prepare_lora_dir(str(extracted_dir), tmp_path / "unused") == extracted_dir


def test_prepare_lora_dir_rejects_missing_or_invalid(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        _prepare_lora_dir(str(tmp_path / "missing.tar.gz"), tmp_path / "u1")

    bad_dir = tmp_path / "bad_dir"
    bad_dir.mkdir()
    with pytest.raises(ValueError, match="adapter_config.json"):
        _prepare_lora_dir(str(bad_dir), tmp_path / "u2")

    bad_tar = tmp_path / "bad.tar.gz"
    dummy = tmp_path / "dummy.txt"
    dummy.write_text("hi", encoding="utf-8")
    with tarfile.open(bad_tar, "w:gz") as tar:
        tar.add(dummy, arcname="dummy.txt")
    with pytest.raises(ValueError, match="adapter_config.json"):
        _prepare_lora_dir(str(bad_tar), tmp_path / "u3")
