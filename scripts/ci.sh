#!/usr/bin/env bash
# Local CI gate — the same three checks the GitHub workflow runs.
#
#   bash scripts/ci.sh            # ruff + mypy + pytest
#   bash scripts/ci.sh ruff       # only the named checks (ruff|mypy|pytest)
#
# Scope notes:
#   * ruff covers mbi, mbi_api, ui, scripts and tests.
#   * mypy gates the `mbi` package only; `mbi_api` and `ui` still carry
#     pre-existing errors and are added once they are clean.
#   * The 29 `# noqa: C901` markers are a ratchet: remove one when the function
#     is split, never add a new one.
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ -x .venv/bin/python ]]; then
    PY=(.venv/bin/python)
elif command -v uv >/dev/null 2>&1; then
    PY=(uv run --frozen python)
else
    echo "ci: no .venv and no uv on PATH" >&2
    exit 127
fi

checks=("$@")
if [[ ${#checks[@]} -eq 0 ]]; then
    checks=(ruff mypy pytest)
fi

status=0
for check in "${checks[@]}"; do
    case "$check" in
        ruff)
            echo "== ruff"
            "${PY[@]}" -m ruff check mbi mbi_api ui scripts tests || status=1
            ;;
        mypy)
            echo "== mypy (mbi)"
            "${PY[@]}" -m mypy mbi || status=1
            ;;
        pytest)
            echo "== pytest"
            "${PY[@]}" -m pytest -q || status=1
            ;;
        *)
            echo "ci: unknown check '$check' (use ruff|mypy|pytest)" >&2
            exit 2
            ;;
    esac
done

if [[ $status -ne 0 ]]; then
    echo "ci: FAILED" >&2
    exit $status
fi
echo "ci: OK"
