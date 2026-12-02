"""Colab-side bootstrap: unpack the MBI tools, preflight them, then train.

Runs *on the Colab VM*. `run_colab_x_mti.sh` uploads `mbi_ft_tools.tar.gz` (this
file plus `check_ft_dataset.py`, `preflight_colab.py`, `train_unsloth_qwen35.py`)
and the dataset, then executes this file with `colab exec -f`, passing every knob
through `--env MBI_*` because `colab exec -f` forwards no argv.

Modes
-----
``MBI_MODE=preflight``  contract check + chat template + token budget (+ optional smoke).
``MBI_MODE=train``      the same checks, then the full fine-tune and GGUF export.

Both modes end by writing ``/content/finetune_env.lock.txt`` (``pip freeze``) so the
exact environment can be committed and the run reproduced.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from typing import Any


def _env(key: str, default: str = "") -> str:
    return os.environ.get(f"MBI_{key}", default).strip()


def _log(message: str) -> None:
    print(f"[bootstrap] {message}", flush=True)


def _unpack(archive: Path, target: Path) -> None:
    if not archive.is_file():
        _log(f"archive not found at {archive}; assuming tools are already present")
        return
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tar:
        try:
            tar.extractall(target, filter="data")
        except TypeError:  # Python < 3.12 has no extraction filter
            tar.extractall(target)
    _log(f"unpacked {archive} -> {target}")


def _tools_dir(root: Path) -> Path:
    for candidate in (
        root / "tools" / "local_finetune",
        root / "local_finetune",
        root,
    ):
        if (candidate / "preflight_colab.py").is_file():
            return candidate
    raise SystemExit(f"cannot find preflight_colab.py under {root}")


def _run(command: list[str], *, timeout: int | None, stream: bool = True) -> dict[str, Any]:
    """Run a subprocess, streaming its output so long runs stay observable.

    ``colab exec`` fails a call that produces no output for its ``--timeout`` window,
    and a captured run would also hide training progress from the operator.
    """
    _log("running: " + " ".join(command))
    if not stream:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return {
            "returncode": completed.returncode,
            "stdout_tail": completed.stdout[-2000:],
            "stderr_tail": completed.stderr[-2000:],
        }
    tail: list[str] = []
    started = time.time()
    with subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
    ) as child:
        assert child.stdout is not None
        for line in child.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            tail.append(line)
            if len(tail) > 400:
                tail.pop(0)
            if timeout and time.time() - started > timeout:
                child.kill()
                return {"returncode": -1, "stdout_tail": "".join(tail[-40:]), "timeout": True}
        child.wait()
        code = child.returncode
    return {"returncode": code, "stdout_tail": "".join(tail[-40:]), "stderr_tail": ""}


def _freeze(path: Path) -> None:
    proc = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True)
    if proc.returncode == 0 and proc.stdout:
        path.write_text(proc.stdout, encoding="utf-8")
        _log(f"wrote {path} ({len(proc.stdout.splitlines())} packages)")


def main() -> int:
    root = Path(_env("ROOT", "/content"))
    dataset = Path(_env("DATASET", str(root / "train.jsonl")))
    mode = _env("MODE", "preflight").lower()
    max_seq = _env("MAX_SEQ", "2560")
    smoke_rows = _env("SMOKE_ROWS", "50")

    _unpack(Path(_env("ARCHIVE", str(root / "mbi_ft_tools.tar.gz"))), root)
    tools = _tools_dir(root)
    _log(f"tools dir: {tools}")

    if not dataset.is_file():
        print(json.dumps({"ok": False, "error": f"dataset missing: {dataset}"}, ensure_ascii=False))
        return 2

    preflight_cmd = [
        sys.executable,
        str(tools / "preflight_colab.py"),
        "--dataset",
        str(dataset),
        "--model-id",
        _env("MODEL_ID", "unsloth/Qwen3.5-2B"),
        "--max-seq-length",
        max_seq,
    ]
    sha = _env("SHA256")
    if sha:
        preflight_cmd += ["--sha256", sha]
    if mode == "preflight" and smoke_rows not in ("0", ""):
        preflight_cmd += ["--smoke", "--smoke-rows", smoke_rows]
    if _env("SKIP_TOKEN_BUDGET") == "1":
        preflight_cmd.append("--skip-token-budget")

    result: dict[str, Any] = {"mode": mode, "dataset": str(dataset)}
    result["preflight"] = _run(
        preflight_cmd, timeout=int(_env("PREFLIGHT_TIMEOUT", "5400")) or None
    )
    if result["preflight"]["returncode"] != 0:
        _freeze(root / "finetune_env.lock.txt")
        print(json.dumps({"ok": False, **result}, ensure_ascii=False, indent=2))
        return 1

    if mode != "train":
        _freeze(root / "finetune_env.lock.txt")
        print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
        return 0

    out_name = _env("OUT_NAME", "qwen35-2b-xmti-v1-ft")
    out_dir = Path(_env("OUT_DIR", str(root / "gguf_out")))
    train_cmd = [
        sys.executable,
        str(tools / "train_unsloth_qwen35.py"),
        "--model_id",
        _env("MODEL_ID", "unsloth/Qwen3.5-2B"),
        "--out_name",
        out_name,
        "--train_file",
        str(dataset),
        "--out_dir",
        str(out_dir),
        "--epochs",
        _env("EPOCHS", "4"),
        "--lr",
        _env("LR", "1.5e-4"),
        "--max_seq_length",
        max_seq,
    ]
    for env_key, flag in (
        ("BATCH_SIZE", "--batch_size"),
        ("GRAD_ACCUM", "--grad_accum"),
        ("VAL_RATIO", "--val_ratio"),
        ("SAVE_STEPS", "--save_steps"),
        ("LORA_R", "--lora_r"),
        ("LORA_ALPHA", "--lora_alpha"),
        ("INIT_LORA", "--init_lora"),
    ):
        val = _env(env_key)
        if val:
            train_cmd += [flag, val]
    train_timeout = int(_env("TRAIN_TIMEOUT", "0")) or None  # 0/empty = no limit
    result["train"] = _run(train_cmd, timeout=train_timeout)
    exported = sorted(out_dir.glob("*.gguf"))
    exported_lora = sorted(out_dir.glob("*-lora.tar.gz"))
    result["exported"] = [
        {"path": str(p), "mb": round(p.stat().st_size / 1e6, 1)} for p in exported
    ]
    result["lora_exported"] = [
        {"path": str(p), "mb": round(p.stat().st_size / 1e6, 1)} for p in exported_lora
    ]
    _freeze(root / "finetune_env.lock.txt")
    ok = result["train"]["returncode"] == 0 and bool(exported)
    print(json.dumps({"ok": ok, **result}, ensure_ascii=False, indent=2))
    if ok:
        lora_hint = (
            f"  colab download -s <session> {exported_lora[-1]} ./models/{exported_lora[-1].name}\n"
            if exported_lora
            else ""
        )
        print(
            "\nTải về ở máy local:\n"
            f"  colab download -s <session> {exported[-1]} ./models/{exported[-1].name}\n"
            f"{lora_hint}"
            "  colab download -s <session> /content/finetune_env.lock.txt ./\n",
            file=sys.stderr,
        )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
