"""Classify a bounded recent MTI sample without delivery or checkpoint changes."""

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

from mti_digest.chunking import chunk_messages
from mti_digest.codex import CodexRunner
from mti_digest.config import load_config
from mti_digest.configuration.models import TelegramProviderConfig
from mti_digest.models import AppConfig
from mti_digest.report import ReportContext, render_report
from mti_digest.adapters.source.telegram import TelegramMessageSource
from scripts.export_unread_mti import load_environment


SourceFactory = Callable[[TelegramProviderConfig], TelegramMessageSource]
RunnerFactory = Callable[[AppConfig], CodexRunner]


def _rules_projection(config: AppConfig) -> dict[str, object]:
    return {
        "rules_hash": config.rules_hash,
        "rules": [
            {"id": rule.id, "priority": rule.priority, "description": rule.description, "criteria": dict(rule.criteria)}
            for rule in config.rules if rule.enabled
        ],
        "catalogs": dict(config.catalogs),
        "priorities": dict(config.priorities),
        "evidence_policy": dict(config.evidence_policy),
    }


async def analyze(
    config_path: Path,
    output_path: Path,
    limit: int,
    environ: Mapping[str, str],
    source_factory: SourceFactory = TelegramMessageSource,
    runner_factory: RunnerFactory = CodexRunner,
    dotenv_path: Path | None = None,
) -> int:
    """Analyze at most ``limit`` newest messages and write only a local report."""
    environment = load_environment(dotenv_path or PROJECT_ROOT / ".env", environ)
    config = load_config(config_path, environment)
    records = await source_factory(config.telegram).fetch_recent(limit)
    if not records:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("# MTI recent sample\n\nĐã đọc: 0 tin\n", encoding="utf-8")
        return 0
    runner = runner_factory(config)
    run_dir = output_path.parent / ".runs" / "recent-sample"
    projection = _rules_projection(config)
    chunks = chunk_messages(records, config.batch.messages_per_batch, config.batch.max_characters)
    extracted = [await runner.extract(chunk, projection, run_dir) for chunk in chunks]
    source_links = {record.id: record.url for record in records}
    synthesis = await runner.synthesize(extracted, projection, set(source_links), run_dir, source_links=source_links)
    report = render_report(
        synthesis,
        ReportContext(
            processed_ids=synthesis.processed_message_ids or tuple(source_links),
            excluded_ids=synthesis.excluded_message_ids,
            local_time=datetime.now(UTC),
            timezone=config.timezone,
            rules_hash=config.rules_hash,
            pipeline_version="recent-sample",
            run_id="recent-sample",
            priority_ranks=config.priorities,
            read_ids=tuple(source_links),
        ),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report.markdown, encoding="utf-8")
    return len(records)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze a recent MTI sample without delivery")
    parser.add_argument("--config", type=Path, default=Path("config/production.toml"))
    parser.add_argument("--env-file", type=Path, default=PROJECT_ROOT / ".env")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        count = asyncio.run(analyze(args.config, args.output, args.limit, os.environ, dotenv_path=args.env_file))
    except Exception as error:
        print(f"recent analysis failed: {error}", file=sys.stderr)
        return 1
    print(f"analyzed {count} recent MTI messages to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
