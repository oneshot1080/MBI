"""Deterministic Vietnamese Markdown and Telegram summaries for MTI runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from html import escape as html_escape
import json
from typing import Mapping
from unicodedata import normalize
from zoneinfo import ZoneInfo

from .domain.models import RenderedReport as DomainRenderedReport
from .models import DuplicateGroup, Finding, SourceReference, SynthesisResult


# Compatibility re-export for legacy callers. The implementation lives in domain.
RenderedReport = DomainRenderedReport

_DEFAULT_TELEGRAM_MAX_LENGTH = 4_000
_TITLE_LIMIT = 160
_SUMMARY_OVERVIEW_LIMIT = 280


@dataclass(frozen=True, slots=True)
class ReportContext:
    """Trusted run metadata needed to render an audit-friendly report."""

    processed_ids: tuple[int, ...]
    excluded_ids: tuple[int, ...]
    local_time: datetime
    timezone: ZoneInfo
    rules_hash: str
    pipeline_version: str
    run_id: str
    priority_ranks: Mapping[str, int]
    telegram_max_length: int = _DEFAULT_TELEGRAM_MAX_LENGTH
    read_ids: tuple[int, ...] = ()


def render_report(result: SynthesisResult, context: ReportContext) -> RenderedReport:
    """Render a stable Markdown audit record and an HTML-safe Telegram summary."""
    local_time = _as_local_time(context.local_time, context.timezone)
    findings = sorted(result.findings, key=lambda item: _finding_key(item, context.priority_ranks))
    counts = _counts(result, context)
    markdown = _render_markdown(result, context, local_time, findings, counts)
    summary = _render_summary(result, local_time, counts, context.telegram_max_length)
    return RenderedReport(
        summary=summary,
        markdown=markdown,
        filename=_filename(local_time, context.read_ids or context.processed_ids),
        run_id=context.run_id,
    )


def _as_local_time(value: datetime, timezone: ZoneInfo) -> datetime:
    return (
        value.astimezone(timezone) if value.tzinfo is not None else value.replace(tzinfo=timezone)
    )


def _counts(result: SynthesisResult, context: ReportContext) -> dict[str, int]:
    duplicates = sum(len(group.duplicate_message_ids) for group in result.duplicate_groups)
    return {
        "read": len(context.read_ids or context.processed_ids),
        "processed": len(context.processed_ids),
        "excluded": len(context.excluded_ids),
        "duplicates": duplicates,
        "findings": len(result.findings),
    }


def _finding_key(finding: Finding, ranks: Mapping[str, int]) -> tuple[int, float, str, str, str]:
    rank = ranks.get(finding.priority.casefold(), max(ranks.values(), default=0) + 1)
    confidence = float(getattr(finding, "confidence", 0.0))
    title = normalize("NFKD", finding.summary).casefold()
    return (rank, -confidence, title, finding.rule_id.casefold(), _finding_fingerprint(finding))


def _aggregate_findings(findings: tuple[Finding, ...]) -> tuple[dict[str, int], dict[str, int]]:
    by_priority: dict[str, int] = {}
    by_rule: dict[str, int] = {}
    for finding in findings:
        by_priority[finding.priority] = by_priority.get(finding.priority, 0) + 1
        for rule_id in finding.matched_rule_ids or (finding.rule_id,):
            by_rule[rule_id] = by_rule.get(rule_id, 0) + 1
    return by_priority, by_rule


def _finding_fingerprint(finding: Finding) -> str:
    """Produce a complete stable tie-breaker from message-derived finding data."""
    payload = {
        "evidence": sorted(finding.evidence),
        "source_refs": [
            {"link": reference.link, "message_id": reference.message_id}
            for reference in sorted(finding.source_refs, key=_source_key)
        ],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _source_key(reference: SourceReference) -> tuple[int, str]:
    return (reference.message_id, reference.link or "")


def _render_summary(
    result: SynthesisResult, local_time: datetime, counts: Mapping[str, int], maximum: int
) -> str:
    limit = min(maximum, _DEFAULT_TELEGRAM_MAX_LENGTH)
    if limit < 1:
        raise ValueError("telegram_max_length must be positive")
    overview = html_escape(_truncate(result.summary, _SUMMARY_OVERVIEW_LIMIT))
    status = (
        f"không phát hiện nội dung phù hợp · {overview}" if not counts["findings"] else overview
    )
    priority_counts, rule_counts = _aggregate_findings(result.findings)
    aggregate_priorities = (
        " · ".join(f"{name}: {count}" for name, count in sorted(priority_counts.items()))
        or "không có"
    )
    aggregate_rules = (
        " · ".join(f"{name}: {count}" for name, count in sorted(rule_counts.items())) or "không có"
    )
    text = (
        f"MTI Digest · {local_time:%H:%M %d/%m/%Y}\n"
        f"Đã đọc: {counts['read']} tin · Findings: {counts['findings']}\n"
        f"Ưu tiên: {aggregate_priorities}\nQuy tắc: {aggregate_rules}\n{status}"
    )
    return _truncate(text, limit)


def _render_markdown(
    result: SynthesisResult,
    context: ReportContext,
    local_time: datetime,
    findings: list[Finding],
    counts: Mapping[str, int],
) -> str:
    lines = [
        "# MTI Digest",
        "",
        "## Thông tin lô",
        f"- Thời điểm: {local_time:%H:%M %d/%m/%Y} ({_markdown_escape(context.timezone.key)})",
        f"- Run ID: `{_markdown_escape(context.run_id)}`",
        "",
        "## Tổng quan",
        _markdown_escape(result.summary),
        "",
        "## Số liệu",
        f"- Đã đọc: {counts['read']}",
        f"- Đã xử lý: {counts['processed']}",
        f"- Loại trừ: {counts['excluded']}",
        f"- Tin trùng: {counts['duplicates']}",
        f"- Findings: {counts['findings']}",
        "- Message IDs đã xử lý: "
        + (", ".join(map(str, sorted(context.processed_ids))) or "Không có"),
        "",
        "## Thống kê phát hiện",
        "- Theo ưu tiên: "
        + (
            ", ".join(
                f"{key}={value}"
                for key, value in sorted(_aggregate_findings(result.findings)[0].items())
            )
            or "Không có"
        ),
        "- Theo quy tắc: "
        + (
            ", ".join(
                f"{key}={value}"
                for key, value in sorted(_aggregate_findings(result.findings)[1].items())
            )
            or "Không có"
        ),
        "",
        "## Phát hiện",
    ]
    if not findings:
        lines.append("Không phát hiện nội dung phù hợp.")
    for index, finding in enumerate(findings, start=1):
        lines.extend(_render_finding(index, finding))
    lines.extend(_render_exclusions(context.excluded_ids))
    lines.extend(_render_duplicates(result.duplicate_groups))
    lines.extend(
        [
            "## Tính toàn vẹn",
            f"- Rules hash: `{_markdown_escape(context.rules_hash)}`",
            f"- Pipeline version: `{_markdown_escape(context.pipeline_version)}`",
            f"- Run ID: `{_markdown_escape(context.run_id)}`",
        ]
    )
    return "\n".join(lines) + "\n"


def _render_finding(index: int, finding: Finding) -> list[str]:
    lines = [
        "",
        f"### {index}. [{_markdown_escape(finding.priority)}] {_markdown_escape(_truncate(finding.summary, _TITLE_LIMIT))}",
        f"- Độ tin cậy: {finding.confidence:.2f}",
        "- Quy tắc: "
        + ", ".join(
            f"`{_markdown_escape(rule)}`"
            for rule in sorted(finding.matched_rule_ids or (finding.rule_id,))
        ),
        "- Bằng chứng:",
    ]
    lines.extend(f"  - {_markdown_escape(evidence)}" for evidence in sorted(finding.evidence))
    lines.append("- Nguồn:")
    lines.extend(
        f"  - {_source_markdown(reference)}"
        for reference in sorted(finding.source_refs, key=_source_key)
    )
    if finding.exploitation_status:
        lines.append(f"- Khai thác: {_markdown_escape(finding.exploitation_status)}")
    for label, values in (
        ("CVE", finding.cves),
        ("CVSS", finding.cvss),
        ("Sản phẩm", finding.affected_products),
        ("Nền tảng", finding.platforms),
        ("Khu vực", finding.regions),
        ("Mục tiêu", finding.targets),
        ("Mã độc/tác nhân", finding.malware_or_actor),
        ("Bất định", finding.uncertainty),
        ("Khuyến nghị", finding.recommended_actions),
    ):
        if values:
            lines.append(
                f"- {label}: " + "; ".join(_markdown_escape(value) for value in sorted(values))
            )
    return lines


def _render_exclusions(excluded_ids: tuple[int, ...]) -> list[str]:
    value = ", ".join(str(message_id) for message_id in sorted(excluded_ids)) or "Không có"
    return ["", "## Loại trừ", f"- Message IDs: {value}"]


def _render_duplicates(groups: tuple[DuplicateGroup, ...]) -> list[str]:
    lines = ["", "## Nhóm tin trùng"]
    if not groups:
        return [*lines, "Không có."]
    for group in sorted(groups, key=lambda item: item.canonical_message_id):
        duplicate_ids = ", ".join(str(item) for item in sorted(group.duplicate_message_ids))
        lines.append(f"- Canonical {group.canonical_message_id}; trùng: {duplicate_ids}")
        lines.extend(
            f"  - {_source_markdown(reference)}"
            for reference in sorted(group.source_refs, key=_source_key)
        )
    return lines


def _source_markdown(reference: SourceReference) -> str:
    label = f"Tin {reference.message_id}"
    if reference.link is None:
        return label
    return f"[{label}](<{_markdown_escape_url(reference.link)}>)"


def _markdown_escape(value: str) -> str:
    return "".join(
        f"\\{character}" if character in r"\\`*_{}[]<>()#+!|" else character for character in value
    )


def _markdown_escape_url(value: str) -> str:
    return value.replace("\\", "%5C").replace(">", "%3E").replace("\n", "")


def _truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: max(limit - 1, 0)] + "…"


def _filename(local_time: datetime, processed_ids: tuple[int, ...]) -> str:
    if not processed_ids:
        return f"mti-digest_{local_time:%Y-%m-%d_%H%M}_ids-none.md"
    return f"mti-digest_{local_time:%Y-%m-%d_%H%M}_ids-{min(processed_ids)}-{max(processed_ids)}.md"
