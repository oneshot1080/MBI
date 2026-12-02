#!/usr/bin/env bash
# Orchestrate a full Colab fine-tune run for the x-mti-news student model.
#
# One command does: create session -> install pinned env -> upload tools+dataset ->
# run preflight (+ smoke train) -> optionally run the full train -> download GGUF and
# the frozen environment -> stop the session (unless --keep).
#
# Usage:
#   bash tools/local_finetune/run_colab_x_mti.sh preflight
#   bash tools/local_finetune/run_colab_x_mti.sh train --gpu L4
#   bash tools/local_finetune/run_colab_x_mti.sh train --init-lora models/qwen35-2b-xmti-v3-ft-lora.tar.gz
#   bash tools/local_finetune/run_colab_x_mti.sh train --keep --session mbi-x-ft
#
# Nothing here talks to a shared/production system: it only creates an ephemeral
# Colab VM, uploads this repo's own dataset, and downloads artifacts back.
set -euo pipefail

MODE="${1:-preflight}"
shift || true

SESSION="${MBI_COLAB_SESSION:-mbi-x-ft}"
GPU="${MBI_COLAB_GPU:-T4}"
MODEL_ID="${MBI_MODEL_ID:-unsloth/Qwen3.5-2B}"
OUT_NAME="${MBI_OUT_NAME:-qwen35-2b-xmti-v3-ft}"
EPOCHS="${MBI_EPOCHS:-4}"
LR="${MBI_LR:-1.5e-4}"
MAX_SEQ="${MBI_MAX_SEQ:-2048}"
BATCH_SIZE="${MBI_BATCH_SIZE:-0}"
GRAD_ACCUM="${MBI_GRAD_ACCUM:-0}"
VAL_RATIO="${MBI_VAL_RATIO:-0.05}"
SAVE_STEPS="${MBI_SAVE_STEPS:-100}"
LORA_R="${MBI_LORA_R:-16}"
LORA_ALPHA="${MBI_LORA_ALPHA:-32}"
INIT_LORA="${MBI_INIT_LORA:-}"
SMOKE_ROWS="${MBI_SMOKE_ROWS:-50}"
DOWNLOAD_DIR="${MBI_DOWNLOAD_DIR:-models}"
KEEP=0

DATASET_LOCAL="data/x-mti-news/finetune/train_upload.jsonl"
MANIFEST_LOCAL="data/x-mti-news/work/gold_labeling/upload_manifest.json"
TOOLS_DIR="tools/local_finetune"
ARCHIVE="/tmp/mbi_ft_tools.tar.gz"

while [ $# -gt 0 ]; do
  case "$1" in
    --session) SESSION="$2"; shift 2 ;;
    --gpu) GPU="$2"; shift 2 ;;
    --epochs) EPOCHS="$2"; shift 2 ;;
    --out-name) OUT_NAME="$2"; shift 2 ;;
    --init-lora) INIT_LORA="$2"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

case "$MODE" in
  preflight|train) ;;
  *) echo "usage: $0 {preflight|train} [--gpu T4] [--session NAME] [--keep]" >&2; exit 2 ;;
esac

cd "$(dirname "$0")/../.."
[ -f "$DATASET_LOCAL" ] || { echo "missing $DATASET_LOCAL (see tools/local_finetune/README.md)" >&2; exit 1; }

if [ -n "${MBI_DATASET_SHA:-}" ]; then
  DATASET_SHA="$MBI_DATASET_SHA"
elif [ -f "$MANIFEST_LOCAL" ]; then
  DATASET_SHA="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sha256"])' "$MANIFEST_LOCAL")"
else
  DATASET_SHA="$(sha256sum "$DATASET_LOCAL" | awk '{print $1}')"
fi

echo "== compute budget =="
colab usage || true

if colab status -s "$SESSION" >/dev/null 2>&1; then
  echo "== reusing existing session: $SESSION =="
else
  echo "== session: $SESSION ($GPU) =="
  colab new -s "$SESSION" --gpu "$GPU"
fi

echo "== install pinned env =="
colab install -s "$SESSION" -r "$TOOLS_DIR/requirements-finetune.txt"

echo "== upload tools + dataset =="
tar czf "$ARCHIVE" \
  "$TOOLS_DIR/check_ft_dataset.py" "$TOOLS_DIR/preflight_colab.py" \
  "$TOOLS_DIR/train_unsloth_qwen35.py" "$TOOLS_DIR/_colab_bootstrap.py"
colab upload -s "$SESSION" "$ARCHIVE" /content/mbi_ft_tools.tar.gz
colab upload -s "$SESSION" "$DATASET_LOCAL" /content/train.jsonl

REMOTE_INIT_LORA=""
if [ -n "$INIT_LORA" ]; then
  if [ -d "$INIT_LORA" ]; then
    INIT_LORA_UPLOAD="/tmp/mbi_init_lora.tar.gz"
    tar czf "$INIT_LORA_UPLOAD" -C "$INIT_LORA" .
  elif [ -f "$INIT_LORA" ]; then
    INIT_LORA_UPLOAD="$INIT_LORA"
  else
    echo "missing --init-lora path: $INIT_LORA" >&2
    exit 1
  fi
  echo "== upload initial LoRA =="
  colab upload -s "$SESSION" "$INIT_LORA_UPLOAD" /content/init_lora.tar.gz
  REMOTE_INIT_LORA="/content/init_lora.tar.gz"
fi

echo "== bootstrap ($MODE) =="
RUN_TIMEOUT=5400
[ "$MODE" = "train" ] && RUN_TIMEOUT=0   # 0 = không giới hạn, train chạy dài
colab exec -s "$SESSION" --timeout "$RUN_TIMEOUT" -f "$TOOLS_DIR/_colab_bootstrap.py" \
  --env "MBI_MODE=$MODE" \
  --env "MBI_SHA256=$DATASET_SHA" \
  --env "MBI_MODEL_ID=$MODEL_ID" \
  --env "MBI_OUT_NAME=$OUT_NAME" \
  --env "MBI_EPOCHS=$EPOCHS" \
  --env "MBI_LR=$LR" \
  --env "MBI_MAX_SEQ=$MAX_SEQ" \
  --env "MBI_BATCH_SIZE=$BATCH_SIZE" \
  --env "MBI_GRAD_ACCUM=$GRAD_ACCUM" \
  --env "MBI_VAL_RATIO=$VAL_RATIO" \
  --env "MBI_SAVE_STEPS=$SAVE_STEPS" \
  --env "MBI_LORA_R=$LORA_R" \
  --env "MBI_LORA_ALPHA=$LORA_ALPHA" \
  --env "MBI_INIT_LORA=$REMOTE_INIT_LORA" \
  --env "MBI_SMOKE_ROWS=$SMOKE_ROWS" \
  --env "MBI_STREAM=1"

if [ "$MODE" = "train" ]; then
  echo "== download GGUF + best LoRA + frozen env =="
  mkdir -p "$DOWNLOAD_DIR"
  colab download -s "$SESSION" "/content/gguf_out/${OUT_NAME}-q4_k_m.gguf" "$DOWNLOAD_DIR/${OUT_NAME}-q4_k_m.gguf"
  colab download -s "$SESSION" "/content/gguf_out/${OUT_NAME}-lora.tar.gz" "$DOWNLOAD_DIR/${OUT_NAME}-lora.tar.gz"
  colab download -s "$SESSION" /content/finetune_env.lock.txt "$TOOLS_DIR/finetune_env.lock.txt"
  ls -lh "$DOWNLOAD_DIR/${OUT_NAME}-q4_k_m.gguf" "$DOWNLOAD_DIR/${OUT_NAME}-lora.tar.gz"
fi

if [ "$KEEP" -eq 0 ]; then
  echo "== stop session =="
  colab stop -s "$SESSION"
else
  echo "session $SESSION kept alive (--keep)"
fi
