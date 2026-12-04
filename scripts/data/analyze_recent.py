"""Analyze a bounded recent MTI sample without delivery or checkpoint changes."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Mapping
from pathlib import Path

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mbi.local_runtime import prepare_local_environment  # noqa: E402
from scripts.data.export_unread import load_environment  # noqa: E402, I001
from scripts.production_client import load_profile_application  # noqa: E402, I001


async def analyze(
    profile_id: str,
    output_path: Path,
    limit: int,
    environ: Mapping[str, str],
    dotenv_path: Path,
) -> int:
    env = load_environment(dotenv_path, environ)
    prepare_local_environment(PROJECT_ROOT, environ=env)
    application = load_profile_application(profile_id, env)
    return await application.analyze_recent(limit, output_path)


def main(argv: list[str] | None = None) -> int:
    prepare_local_environment(PROJECT_ROOT, environ=os.environ)
    parser = argparse.ArgumentParser(description="Analyze a recent sample without delivery")
    parser.add_argument(
        "--profile",
        "-p",
        type=str,
        required=True,
        help="channel profile ID (e.g. mti, sni)",
    )
    parser.add_argument("--env-file", type=Path, default=PROJECT_ROOT / ".env")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        count = asyncio.run(
            analyze(
                args.profile,
                args.output,
                args.limit,
                os.environ,
                args.env_file,
            )
        )
    except Exception as error:
        print(f"recent analysis failed: {error}", file=sys.stderr)
        return 1
    print(f"analyzed {count} recent messages to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
