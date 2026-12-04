#!/usr/bin/env bash
# Launch the local fine-tuned model for MBI.
#
# The server definition lives in docker-compose.yml (service `local-llm`), so
# this wrapper only forwards to it. One definition, no drift between the
# compose flags and a hand-written llama-server command line.
#
#   tools/finetune/serve/run_local_server.sh            # start in background
#   tools/finetune/serve/run_local_server.sh logs       # follow logs
#   tools/finetune/serve/run_local_server.sh stop       # stop
#
# Model file and port come from .env:
#   LOCAL_LLM_MODEL_FILE   (default qwen35-2b-xmti-v3-ft-q4_k_m.gguf)
#   LOCAL_LLM_PORT         (default 18080)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT"

CMD="${1:-start}"

case "$CMD" in
  start)
    docker compose --profile local-llm up -d local-llm
    PORT="${LOCAL_LLM_PORT:-18080}"
    echo "local-llm up on http://127.0.0.1:${PORT}/v1 (profile: local-llm)"
    ;;
  stop)
    docker compose --profile local-llm stop local-llm
    ;;
  logs)
    docker compose --profile local-llm logs -f local-llm
    ;;
  *)
    echo "usage: $0 [start|stop|logs]" >&2
    exit 2
    ;;
esac
