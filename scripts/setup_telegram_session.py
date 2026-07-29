"""Interactively create the service-owned Telegram source session.

Run this only under the ``mti-digest`` service account on the production
host.  Authentication prompts are emitted by Telethon; neither credentials
nor session contents are ever written to stdout by this helper.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from telethon import TelegramClient

from mti_digest.configuration import load_production_config

STATE_ROOT = Path("/var/lib/mti-digest")


def _required_environment(name: str) -> str:
    try:
        value = os.environ[name]
    except KeyError as error:
        raise SystemExit(f"Missing required environment variable: {name}") from error
    if not value:
        raise SystemExit(f"Missing required environment variable: {name}")
    return value


def _session_path() -> Path:
    raw_path = Path(_required_environment("MTI_SOURCE_SESSION"))
    try:
        session_path = raw_path.resolve(strict=False)
        session_path.relative_to(STATE_ROOT)
    except ValueError as error:
        raise SystemExit("MTI_SOURCE_SESSION must be under /var/lib/mti-digest") from error
    return session_path


def _prepare_parent(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)


async def setup(config_path: Path) -> None:
    api_id = int(_required_environment("MTI_API_ID"))
    api_hash = _required_environment("MTI_API_HASH")
    session_path = _session_path()
    _prepare_parent(session_path)

    config = load_production_config(config_path, os.environ)
    if config.providers.telegram.session.resolve(strict=False) != session_path:
        raise SystemExit("MTI_SOURCE_SESSION does not match the supplied configuration")

    client = TelegramClient(str(session_path), api_id, api_hash)
    try:
        await client.start()
        await client.get_entity(config.providers.telegram.source_channel)
    except Exception:
        raise SystemExit("Telegram authentication or source-channel access failed") from None
    finally:
        await client.disconnect()
    print("Telegram session is ready and source-channel access was verified.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create the MTI Telegram source session")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)

    import asyncio

    asyncio.run(setup(args.config))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
