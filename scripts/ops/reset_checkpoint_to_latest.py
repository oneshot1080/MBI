"""Safely advance/reset MTI checkpoint to the latest message on the source channel."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.data.export_unread import load_environment  # noqa: E402
from scripts.production_client import load_profile_application  # noqa: E402


async def reset_to_latest(
    profile_id: str,
    env_file: Path,
) -> int:
    environment = load_environment(env_file, os.environ)
    application = load_profile_application(profile_id, environment)
    previous, checkpoint = await application.reset_checkpoint_to_latest()
    print(f"reset checkpoint: {previous} -> {checkpoint}")
    return checkpoint


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reset checkpoint to the newest message on the source channel"
    )
    parser.add_argument(
        "--profile",
        "-p",
        type=str,
        required=True,
        help="channel profile ID (e.g. mti, sni)",
    )
    parser.add_argument("--env-file", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        asyncio.run(reset_to_latest(args.profile, args.env_file))
    except Exception as error:
        print(f"reset checkpoint failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
