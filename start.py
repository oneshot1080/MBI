from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from mbi.local_runtime import (
    check_local_readiness,
    fatal_readiness_errors,
    prepare_local_environment,
)


class _AccessEndpointFilter(logging.Filter):
    """Filter out high-frequency polling and healthcheck requests from console logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return "/health" not in msg and "/api/realtime/status" not in msg


def server_options() -> dict[str, object]:
    try:
        port = int(os.environ.get("MBI_PORT", "8501"))
    except ValueError as error:
        raise ValueError("MBI_PORT must be an integer between 1 and 65535") from error
    if not 1 <= port <= 65535:
        raise ValueError("MBI_PORT must be an integer between 1 and 65535")
    host = os.environ.get("MBI_HOST", "127.0.0.1")
    return {"host": host, "port": port}


def main() -> int:
    if "--help" in sys.argv or "-h" in sys.argv:
        print("Usage: python start.py")
        print("\nStarts the MBI Windows Native Console and Session-based Realtime Engine.")
        print("\nOptions / Environment Variables:")
        print("  MBI_SESSION_REALTIME=1       Enable in-process realtime listener (default: 1)")
        print("  MBI_REALTIME_PROFILES=mti    Comma-separated profiles to monitor (default: mti)")
        print("  MBI_PORT=8501                Web Console port (default: 8501)")
        print("\nPowerShell Launcher:")
        print("  .\\Start-MBI.ps1 [-Profile mti] [-NoBrowser] [-NoRealtime]")
        return 0

    root = Path(__file__).resolve().parent
    layout = prepare_local_environment(root, os.environ)
    os.environ.setdefault("MBI_SESSION_REALTIME", "1")
    active_profiles = os.environ.setdefault("MBI_REALTIME_PROFILES", "mti")
    profile_ids = tuple(p.strip() for p in active_profiles.split(",") if p.strip())
    errors = check_local_readiness(
        layout,
        os.environ,
        profile_ids=profile_ids if os.environ["MBI_SESSION_REALTIME"] == "1" else (),
    )
    try:
        options = server_options()
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    fatal_errors = fatal_readiness_errors(errors)
    if fatal_errors:
        print("MBI_local is not ready:\n- " + "\n- ".join(errors), file=sys.stderr)
        return 2
    if os.environ.get("MBI_LOCAL_WINDOWS") == "1":
        from filelock import FileLock, Timeout

        lock_path = layout.data_root / "admin" / ".console.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(lock_path, timeout=0):
                pass
        except Timeout:
            print(
                f"MBI_local is not ready:\n- active MBI Console already running (locked: {lock_path})",
                file=sys.stderr,
            )
            return 2
    if errors:
        print("MBI_local readiness warnings:\n- " + "\n- ".join(errors), file=sys.stderr)

    print("\n=======================================================")
    print(f"  MBI Windows Console: http://{options['host']}:{options['port']}")
    print(
        f"  Session Realtime Engine: {'Active for [' + active_profiles + ']' if os.environ['MBI_SESSION_REALTIME'] == '1' else 'OFF'}"
    )
    print("  Press Ctrl+C to stop the session cleanly")
    print("=======================================================\n")

    import uvicorn

    logging.getLogger("uvicorn.access").addFilter(_AccessEndpointFilter())
    uvicorn.run("mbi_api.app:app", server_header=False, **options)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
