"""Safely rebase MTI state to replay a bounded recent Telegram window."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mti_digest.adapters.source.telegram import TelegramMessageSource  # noqa: E402
from mti_digest.adapters.state import (  # noqa: E402
    FilesystemCheckpointRepository,
    FilesystemRunLock,
)
from mti_digest.configuration import load_production_config  # noqa: E402
from mti_digest.domain.models import Checkpoint  # noqa: E402
from mti_digest.errors import StateError  # noqa: E402
from scripts.export_unread_mti import load_environment  # noqa: E402


async def rebase(config_path: Path, limit: int, env_file: Path) -> int:
    if limit < 1:
        raise StateError("recent replay limit must be positive")
    environment = load_environment(env_file, os.environ)
    config = load_production_config(config_path, environment)
    state_dir = Path(os.environ.get("MTI_STATE_DIR", "/var/lib/mti-digest"))
    store = FilesystemCheckpointRepository(state_dir)
    with FilesystemRunLock(state_dir / "run.lock"):
        records = await TelegramMessageSource(config.providers.telegram).fetch_recent(limit)
        if not records:
            raise StateError("cannot rebase from an empty source channel")
        checkpoint = min(record.id for record in records) - 1
        previous = store.load_required().last_processed_message_id
        if checkpoint >= previous:
            raise StateError("recent source window does not require a backward rebase")
        store.rebase(Checkpoint(checkpoint))
    print(f"rebased checkpoint: {previous} -> {checkpoint}; replay_count={len(records)}")
    return checkpoint


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebase MTI state to a bounded recent window")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=75)
    args = parser.parse_args(argv)
    try:
        asyncio.run(rebase(args.config, args.limit, args.env_file))
    except Exception as error:
        print(f"rebase failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
