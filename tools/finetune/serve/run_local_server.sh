#!/usr/bin/env bash
# Launch llama-server tuned for MBI's locally fine-tuned v2 model (Arc A370M / Vulkan / CUDA).
set -euo pipefail

MODEL_PATH="${1:-${MBI_LOCAL_MODEL:-models/qwen35-2b-mbi-v2-ft-q4_k_m.gguf}}"
PORT="${PORT:-18080}"
CTX="${CTX:-8192}"
DEV="${DEV:-Vulkan1}"
NP="${NP:-2}"
LLAMA_SERVER="${LLAMA_SERVER:-llama-server}"

if [ -z "$MODEL_PATH" ] || [ ! -f "$MODEL_PATH" ]; then
  echo "Usage: $0 /path/to/qwen35-2b-mbi-v2-ft-q4_k_m.gguf" >&2
  exit 1
fi

EXTRA_FLAGS=()
if [ "$NP" -gt 1 ]; then
  EXTRA_FLAGS+=(-kvu)
fi

exec "$LLAMA_SERVER" \
  -m "$MODEL_PATH" \
  -dev "$DEV" -ngl 99 \
  -c "$CTX" -np "$NP" "${EXTRA_FLAGS[@]}" \
  -fa on -ctk q8_0 -ctv q8_0 \
  --jinja --reasoning off --reasoning-format deepseek \
  --host 127.0.0.1 --port "$PORT"
