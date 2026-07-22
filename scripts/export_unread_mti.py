"""Export currently unread MTI Telegram messages to a Markdown snapshot."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mti_digest.config import load_config
from mti_digest.models import AppConfig, MessageRecord
from mti_digest.source import TelegramSource


SourceFactory = Callable[[AppConfig], TelegramSource]
Clock = Callable[[], datetime]


def render_markdown(records: tuple[MessageRecord, ...], generated_at: datetime) -> str:
    """Render a deterministic, human-readable snapshot of unread messages."""
    lines = [
        "# Unread MTI Messages",
        "",
        f"Generated: {generated_at.isoformat()}",
        f"Count: {len(records)}",
        "",
    ]
    if not records:
        lines.append("No unread messages found.")
        return "\n".join(lines) + "\n"

    for record in records:
        lines.extend((f"## Message {record.id}", ""))
        lines.append(f"- Timestamp: {record.timestamp.isoformat()}")
        if record.url:
            lines.append(f"- Link: {record.url}")
        if record.media_type:
            lines.append(f"- Media: {record.media_type}")
        if record.reply_to_id is not None:
            lines.append(f"- Reply to: {record.reply_to_id}")
        if record.forwarded_from:
            lines.append(f"- Forwarded from: {record.forwarded_from}")
        lines.extend(("", "### Text", "", _fenced_text(record.text), ""))
    return "\n".join(lines)


def _fenced_text(text: str) -> str:
    longest_run = max((len(run) for run in text.split() if set(run) == {"`"}), default=0)
    fence = "`" * max(4, longest_run + 1)
    return f"{fence}text\n{text}\n{fence}"


async def export(
    config_path: Path,
    output_path: Path,
    environ: Mapping[str, str],
    source_factory: SourceFactory = TelegramSource,
    clock: Clock = lambda: datetime.now(UTC),
) -> int:
    """Fetch unread messages and write the snapshot after a successful fetch."""
    config = load_config(config_path, environ)
    source = source_factory(config)
    records = await source.fetch_unread()
    markdown = render_markdown(records, clock())
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(markdown, encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export unread MTI Telegram messages to Markdown")
    parser.add_argument("--config", type=Path, default=Path("config/mti_digest_rules.toml"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(export(args.config, args.output, os.environ))
    except Exception as error:
        print(f"export failed: {error}", file=sys.stderr)
        return 1
    print(f"wrote unread MTI messages to {args.output}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
