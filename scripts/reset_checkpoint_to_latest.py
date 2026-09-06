"""Safely advance/reset MTI checkpoint to the latest message on the source channel."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.export_unread_mti import load_environment  # noqa: E402
from scripts.production_client import load_application  # noqa: E402


async def reset_to_latest(
    config_path: Path | None,
    env_file: Path,
    profile_id: str | None = None,
) -> int:
    environment = load_environment(env_file, os.environ)
    if profile_id:
        from scripts.production_client import load_profile_application

        application = load_profile_application(profile_id, environment)
    else:
        assert config_path is not None
        application = load_application(config_path, environment)
    previous, checkpoint = await application.reset_checkpoint_to_latest()
    print(f"reset checkpoint: {previous} -> {checkpoint}")
    return checkpoint


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reset checkpoint to the newest message on the source channel"
    )
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument(
        "--profile",
        "-p",
        type=str,
        default=None,
        help="channel profile ID (e.g. mti, sni)",
    )
    parser.add_argument("--env-file", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.config and not args.profile:
        parser.error("either --config or --profile is required")
    try:
        asyncio.run(reset_to_latest(args.config, args.env_file, profile_id=args.profile))
    except Exception as error:
        print(f"reset checkpoint failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
