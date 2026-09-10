#!/usr/bin/env python3
"""Root-side parser for the exact MBI admin privileged actions."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Collection, Sequence

ALLOWED_ACTIONS = frozenset(
    {
        "sync",
        "start-triggered",
        "start-realtime",
        "status",
        "reset-checkpoint",
        "apply-profile-transaction",
    }
)
_COMMANDS = {
    "sync": ("/home/user/SNI/deploy.sh", "sync"),
    "start-triggered": ("systemctl", "start", "mti-digest.service"),
    "start-realtime": ("systemctl", "start", "mti-digest-realtime.service"),
    "status": ("/home/user/SNI/deploy.sh", "check"),
    "reset-checkpoint": ("/home/user/SNI/deploy.sh", "sample", "reset"),
    "apply-profile-transaction": (
        "/usr/sbin/runuser",
        "-u",
        "user",
        "--",
        "env",
        "HOME=/home/user",
        "PYTHONPATH=/home/user/SNI",
        "MBI_PROFILE_TRANSACTION_SOURCE=/home/user/SNI",
        "MBI_PROFILE_TRANSACTION_GIT_DIR=/home/user/repo/SNI.git",
        "GIT_AUTHOR_NAME=MBI Admin Console",
        "GIT_AUTHOR_EMAIL=mbi-admin@localhost",
        "GIT_COMMITTER_NAME=MBI Admin Console",
        "GIT_COMMITTER_EMAIL=mbi-admin@localhost",
        "/usr/bin/python3",
        "-m",
        "mbi_api.profile_transactions",
        "--privileged-transaction",
    ),
}
_PROJECT_ROOT = "/home/user/SNI"


def parse_exact_action(
    argv: Sequence[str], allowed_actions: Collection[str] = ALLOWED_ACTIONS
) -> str:
    """Accept exactly one action token from the closed allowlist."""
    if len(argv) != 1 or argv[0] not in allowed_actions:
        raise ValueError("unsupported privileged action")
    return argv[0]


def main(argv: Sequence[str] | None = None) -> int:
    """Run one fixed subprocess vector without invoking a shell."""
    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] in ("-h", "--help"):
        print(f"usage: mbi_admin_privileged.py [{'|'.join(sorted(ALLOWED_ACTIONS))}]")
        return 0
    try:
        action = parse_exact_action(arguments)
    except ValueError:
        return 2
    completed = subprocess.run(
        _COMMANDS[action], cwd=_PROJECT_ROOT, shell=False, check=False
    )
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
