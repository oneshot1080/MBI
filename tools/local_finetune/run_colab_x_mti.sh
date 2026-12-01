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
OUT_NAME="${MBI_OUT_NAME:-qwen35-2b-xmti-v1-ft}"
EPOCHS="${MBI_EPOCHS:-4}"
LR="${MBI_LR:-1.5e-4}"
MAX_SEQ="${MBI_MAX_SEQ:-2560}"
SMOKE_ROWS="${MBI_SMOKE_ROWS:-50}"
DOWNLOAD_DIR="${MBI_DOWNLOAD_DIR:-models}"
KEEP=0

DATASET_LOCAL="data/x-mti-news/finetune/train_upload.jsonl"
DATASET_SHA="495fe82e7dffc7f1f2df433f25081c37dbf4b1bc9141a49ef0cf980803bed6d7"
TOOLS_DIR="tools/local_finetune"
ARCHIVE="/tmp/mbi_ft_tools.tar.gz"

while [ $# -gt 0 ]; do
  case "$1" in
    --session) SESSION="$2"; shift 2 ;;
    --gpu) GPU="$2"; shift 2 ;;
    --epochs) EPOCHS="$2"; shift 2 ;;
    --out-name) OUT_NAME="$2"; shift 2 ;;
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

echo "== compute budget =="
colab usage || true

echo "== session: $SESSION ($GPU) =="
colab new -s "$SESSION" --gpu "$GPU"

echo "== install pinned env =="
colab install -s "$SESSION" -r "$TOOLS_DIR/requirements-finetune.txt"

echo "== upload tools + dataset =="
tar czf "$ARCHIVE" \
  "$TOOLS_DIR/check_ft_dataset.py" "$TOOLS_DIR/preflight_colab.py" \
  "$TOOLS_DIR/train_unsloth_qwen35.py" "$TOOLS_DIR/_colab_bootstrap.py"
colab upload -s "$SESSION" "$ARCHIVE" /content/mbi_ft_tools.tar.gz
colab upload -s "$SESSION" "$DATASET_LOCAL" /content/train.jsonl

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
  --env "MBI_SMOKE_ROWS=$SMOKE_ROWS" \
  --env "MBI_STREAM=1"

if [ "$MODE" = "train" ]; then
  echo "== download GGUF + frozen env =="
  mkdir -p "$DOWNLOAD_DIR"
  colab download -s "$SESSION" "/content/gguf_out/${OUT_NAME}-q4_k_m.gguf" "$DOWNLOAD_DIR/${OUT_NAME}-q4_k_m.gguf"
  colab download -s "$SESSION" /content/finetune_env.lock.txt "$TOOLS_DIR/finetune_env.lock.txt"
  ls -lh "$DOWNLOAD_DIR/${OUT_NAME}-q4_k_m.gguf"
fi

if [ "$KEEP" -eq 0 ]; then
  echo "== stop session =="
  colab stop -s "$SESSION"
else
  echo "session $SESSION kept alive (--keep)"
fi
