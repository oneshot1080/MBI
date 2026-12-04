"""Interactively create the service-owned Telegram source session.

Run this only under the ``mti-digest`` service account on the production
host.  Authentication prompts are emitted by Telethon; neither credentials
nor session contents are ever written to stdout by this helper.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping
from pathlib import Path

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from telethon import TelegramClient  # noqa: E402

from scripts.production_client import load_profile_application  # noqa: E402


def _required_environment(name: str) -> str:
    try:
        value = os.environ[name]
    except KeyError as error:
        raise SystemExit(f"Missing required environment variable: {name}") from error
    if not value:
        raise SystemExit(f"Missing required environment variable: {name}")
    return value


def _prepare_parent(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)


async def setup(profile_id: str) -> None:
    application = load_profile_application(profile_id, os.environ)
    telegram_settings = application.config.providers.get("telegram")
    if not isinstance(telegram_settings, Mapping):
        raise SystemExit(f"Profile '{profile_id}' does not configure a telegram provider")

    api_id = int(
        str(
            telegram_settings.get("api_id") or _required_environment(f"{profile_id.upper()}_API_ID")
        )
    )
    api_hash = str(
        telegram_settings.get("api_hash") or _required_environment(f"{profile_id.upper()}_API_HASH")
    )
    raw_session = str(
        telegram_settings.get("session")
        or _required_environment(f"{profile_id.upper()}_SOURCE_SESSION")
    )
    session_path = Path(raw_session).resolve(strict=False)
    _prepare_parent(session_path)

    source_channel = str(telegram_settings.get("source_channel") or "")

    client = TelegramClient(str(session_path), api_id, api_hash)
    try:
        await client.start()
        if source_channel:
            await client.get_entity(source_channel)
    except Exception:
        raise SystemExit("Telegram authentication or source-channel access failed") from None
    finally:
        await client.disconnect()
    print("Telegram session is ready and source-channel access was verified.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create the Telegram source session")
    parser.add_argument("--profile", "-p", type=str, default="mti", help="channel profile ID")
    parser.add_argument("--config", type=Path, required=False, help="legacy config path")
    args = parser.parse_args(argv)

    profile_id = args.profile or "mti"

    import asyncio

    asyncio.run(setup(profile_id))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
