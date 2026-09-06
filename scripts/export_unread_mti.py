"""Export currently unread MTI Telegram messages to a Markdown snapshot."""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mti_digest.domain.models import Message  # noqa: E402, I001
from scripts.production_client import load_application  # noqa: E402, I001


Clock = Callable[[], datetime]
_DOTENV_KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")


def load_environment(dotenv_path: Path, environ: Mapping[str, str]) -> dict[str, str]:
    """Merge a simple dotenv file beneath the already-exported environment."""
    merged = dict(environ)
    if not dotenv_path.is_file():
        return merged
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, raw_value = line.partition("=")
        key = key.strip()
        if not separator or not _DOTENV_KEY.fullmatch(key) or key in merged:
            continue
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        merged[key] = value
    return merged


def render_markdown(
    records: tuple[Message, ...],
    generated_at: datetime,
    title: str = "Unread MTI Messages",
) -> str:
    """Render a deterministic, human-readable snapshot of unread messages."""
    lines = [
        f"# {title}",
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
    clock: Clock = lambda: datetime.now(UTC),
    dotenv_path: Path | None = None,
    profile_id: str | None = None,
) -> int:
    """Fetch unread messages and write the snapshot after a successful fetch."""
    environment = load_environment(dotenv_path or PROJECT_ROOT / ".env", environ)
    if profile_id:
        from scripts.production_client import load_profile_application

        app = load_profile_application(profile_id, environment)
    else:
        app = load_application(config_path, environment)
    records = await app.unread_messages()
    channel_name = app.profile.name if app.profile else "MTI"
    title = f"Unread {channel_name} Messages" if app.profile else "Unread MTI Messages"
    markdown = render_markdown(records, clock(), title=title)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(markdown, encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export unread Telegram messages to Markdown")
    parser.add_argument("--config", type=Path, default=Path("config/production.toml"))
    parser.add_argument(
        "--profile",
        "-p",
        type=str,
        default=None,
        help="channel profile ID (e.g. mti, sni)",
    )
    parser.add_argument("--env-file", type=Path, default=PROJECT_ROOT / ".env")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(
            export(
                args.config,
                args.output,
                os.environ,
                dotenv_path=args.env_file,
                profile_id=args.profile,
            )
        )
    except Exception as error:
        print(f"export failed: {error}", file=sys.stderr)
        return 1
    print(f"wrote unread messages to {args.output}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
