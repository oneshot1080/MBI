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
from typing import Protocol, cast

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mti_digest.application.stages import chunk_messages  # noqa: E402, I001
from mti_digest.configuration import ProductionConfig  # noqa: E402, I001
from mti_digest.domain.models import (  # noqa: E402, I001
    AnalysisPolicy,
    AnalysisRule,
    JsonValue,
    Message,
    ReportContext,
)
from scripts.export_unread_mti import load_environment  # noqa: E402, I001
from scripts.production_client import load_application  # noqa: E402, I001


def _policy(config: ProductionConfig) -> AnalysisPolicy:
    return AnalysisPolicy(
        config.bundle_hash,
        tuple(
            AnalysisRule(rule.id, rule.priority, rule.description, _json_mapping(rule.criteria))
            for rule in config.rules.rules
            if rule.enabled
        ),
        _json_mapping(config.rules.catalogs),
        config.rules.priorities,
        _json_mapping(config.rules.evidence_policy),
    )


async def analyze(
    config_path: Path, output_path: Path, limit: int, environ: Mapping[str, str], dotenv_path: Path
) -> int:
    application = load_application(config_path, load_environment(dotenv_path, environ))
    config = application.config
    records = await cast(RecentSource, application.source).fetch_recent(limit)
    if not records:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("# MTI recent sample\n\nRead: 0 messages\n", encoding="utf-8")
        return 0
    policy = _policy(config)
    analyzer = application.analyzer
    run_dir = output_path.parent / ".runs" / "recent-sample"
    chunks = chunk_messages(
        records, config.pipeline.messages_per_batch, config.pipeline.max_characters
    )
    extracted = await asyncio.gather(
        *(
            analyzer.extract(chunk, policy, run_dir / f"extract-{index:04d}")
            for index, chunk in enumerate(chunks)
        )
    )
    analysis = await analyzer.synthesize(
        tuple(extracted),
        policy,
        frozenset(record.id for record in records),
        run_dir / "synthesize",
        source_links={record.id: record.url for record in records},
    )
    report = application.renderer.render(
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


def _json_mapping(values: Mapping[str, object]) -> Mapping[str, JsonValue]:
    return MappingProxyType({str(key): _json_value(value) for key, value in values.items()})


def _json_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (tuple, list)):
        return tuple(_json_value(item) for item in value)
    if isinstance(value, Mapping):
        return _json_mapping(value)
    raise ValueError(f"unsupported configured JSON value: {type(value).__name__}")


class RecentSource(Protocol):
    async def fetch_recent(self, limit: int) -> tuple[Message, ...]: ...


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
