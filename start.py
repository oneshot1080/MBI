from __future__ import annotations

import os
import sys
from pathlib import Path

from mbi.local_runtime import check_local_readiness, prepare_local_environment


def server_options() -> dict[str, object]:
    return {"host": "127.0.0.1", "port": 8501}


def main() -> int:
    root = Path(__file__).resolve().parent
    layout = prepare_local_environment(root, os.environ)
    errors = check_local_readiness(layout, os.environ)
    if errors:
        print("MBI_local is not ready:\n- " + "\n- ".join(errors), file=sys.stderr)
        return 2
    import uvicorn

    uvicorn.run("mbi_api.app:app", **server_options())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
