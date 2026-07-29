"""Analyze a bounded recent MTI sample without delivery or checkpoint changes."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mti_digest.adapters.analysis.codex import CodexAnalysisAdapter  # noqa: E402, I001
from mti_digest.adapters.report.markdown import MarkdownReportAdapter  # noqa: E402, I001
from mti_digest.adapters.source.telegram import TelegramMessageSource  # noqa: E402, I001
from mti_digest.application.stages import chunk_messages  # noqa: E402, I001
from mti_digest.configuration import ProductionConfig, load_production_config  # noqa: E402, I001
from mti_digest.domain.models import AnalysisPolicy, AnalysisRule, ReportContext  # noqa: E402, I001
from scripts.export_unread_mti import load_environment  # noqa: E402, I001


def _policy(config: ProductionConfig) -> AnalysisPolicy:
    return AnalysisPolicy(
        config.bundle_hash,
        tuple(
            AnalysisRule(rule.id, rule.priority, rule.description, rule.criteria)
            for rule in config.rules.rules
            if rule.enabled
        ),
        config.rules.catalogs,
        config.rules.priorities,
        config.rules.evidence_policy,
    )


async def analyze(
    config_path: Path, output_path: Path, limit: int, environ: Mapping[str, str], dotenv_path: Path
) -> int:
    config = load_production_config(config_path, load_environment(dotenv_path, environ))
    records = await TelegramMessageSource(config.providers.telegram).fetch_recent(limit)
    if not records:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("# MTI recent sample\n\nRead: 0 messages\n", encoding="utf-8")
        return 0
    policy = _policy(config)
    analyzer = CodexAnalysisAdapter(config)
    run_dir = output_path.parent / ".runs" / "recent-sample"
    chunks = chunk_messages(
        records, config.pipeline.messages_per_batch, config.pipeline.max_characters
    )
    extracted = tuple(
        await analyzer.extract(chunk, policy, run_dir / f"extract-{index:04d}")
        for index, chunk in enumerate(chunks)
    )
    analysis = await analyzer.synthesize(
        extracted,
        policy,
        frozenset(record.id for record in records),
        run_dir / "synthesize",
        source_links={record.id: record.url for record in records},
    )
    report = MarkdownReportAdapter().render(
        analysis,
        ReportContext(
            tuple(record.id for record in records),
            analysis.excluded_message_ids,
            datetime.now(UTC),
            config.service.timezone,
            config.bundle_hash,
            "recent-sample",
            "recent-sample",
            MappingProxyType(dict(config.rules.priorities)),
            read_ids=tuple(record.id for record in records),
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
        count = asyncio.run(
            analyze(args.config, args.output, args.limit, os.environ, args.env_file)
        )
    except Exception as error:
        print(f"recent analysis failed: {error}", file=sys.stderr)
        return 1
    print(f"analyzed {count} recent MTI messages to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
