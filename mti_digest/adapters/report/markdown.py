"""Deterministic Markdown and Telegram summary renderer."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from html import escape
from typing import Mapping
from unicodedata import normalize
from zoneinfo import ZoneInfo

from mti_digest.domain.incidents import IncidentDecision
from mti_digest.domain.models import (
    AnalysisResult,
    DuplicateGroup,
    Finding,
    RenderedReport,
    ReportContext,
    SourceReference,
)

_MAX_TELEGRAM_LENGTH = 4_000


class MarkdownReportAdapter:
    """Render trusted domain analysis into transport-ready report values."""

    def render(self, result: AnalysisResult, context: ReportContext) -> RenderedReport:
        local_time = _local_time(context.local_time, context.timezone)
        findings = sorted(result.findings, key=lambda f: _finding_key(f, context.priority_ranks))
        visible = _project_findings(findings, context)
        counts = _counts(result, context)
        return RenderedReport(
            summary=_summary(
                result.summary, tuple(visible), local_time, counts, context.telegram_max_length
            ),
            markdown=_markdown(result, context, local_time, visible, counts),
            filename=_filename(local_time, context.read_ids or context.processed_ids),
            run_id=context.run_id,
            counters=context.incident_counts,
        )


def _local_time(value: datetime, timezone: ZoneInfo) -> datetime:
    return value.astimezone(timezone) if value.tzinfo else value.replace(tzinfo=timezone)


def _counts(result: AnalysisResult, context: ReportContext) -> dict[str, int]:
    return {
        "read": len(context.read_ids or context.processed_ids),
        "processed": len(context.processed_ids),
        "excluded": len(context.excluded_ids),
        "duplicates": sum(len(group.duplicate_message_ids) for group in result.duplicate_groups),
        "findings": len(result.findings),
    }


def _finding_key(finding: Finding, ranks: Mapping[str, int]) -> tuple[int, float, str, str, str]:
    rank = ranks.get(finding.priority.casefold(), max(ranks.values(), default=0) + 1)
    fingerprint = json.dumps(
        {
            "evidence": sorted(finding.evidence),
            "sources": [
                {"id": ref.message_id, "link": ref.link}
                for ref in sorted(
                    finding.source_refs, key=lambda ref: (ref.message_id, ref.link or "")
                )
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return (
        rank,
        -float(finding.confidence),
        normalize("NFKD", finding.summary).casefold(),
        finding.rule_id.casefold(),
        fingerprint,
    )


def _aggregates(findings: tuple[Finding, ...]) -> tuple[dict[str, int], dict[str, int]]:
    priorities: dict[str, int] = {}
    rules: dict[str, int] = {}
    for finding in findings:
        priorities[finding.priority] = priorities.get(finding.priority, 0) + 1
        for rule in finding.matched_rule_ids or (finding.rule_id,):
            rules[rule] = rules.get(rule, 0) + 1
    return priorities, rules


def _summary(
    summary: str,
    findings: tuple[Finding, ...],
    local_time: datetime,
    counts: Mapping[str, int],
    maximum: int,
) -> str:
    if maximum < 1:
        raise ValueError("telegram_max_length must be positive")
    priorities, rules = _aggregates(findings)
    overview = escape(_truncate(summary, 280))
    status = overview if counts["findings"] else f"không phát hiện nội dung phù hợp · {overview}"
    text = (
        f"MTI Digest · {local_time:%H:%M %d/%m/%Y}\n"
        f"Đã đọc: {counts['read']} tin · Findings: {counts['findings']}\n"
        f"Ưu tiên: {' · '.join(f'{k}: {v}' for k, v in sorted(priorities.items())) or 'không có'}\n"
        f"Quy tắc: {' · '.join(f'{k}: {v}' for k, v in sorted(rules.items())) or 'không có'}\n{status}"
    )
    return _truncate(text, min(maximum, _MAX_TELEGRAM_LENGTH))


def _markdown(
    result: AnalysisResult,
    context: ReportContext,
    local_time: datetime,
    findings: list[Finding],
    counts: Mapping[str, int],
) -> str:
    priorities, rules = _aggregates(tuple(findings))
    lines = [
        "# MTI Digest",
        "",
        "## Thông tin lô",
        f"- Thời điểm: {local_time:%H:%M %d/%m/%Y} ({_escape(context.timezone.key)})",
        f"- Run ID: `{_escape(context.run_id)}`",
        "",
        "## Tổng quan",
        _escape(result.summary),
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
        + (", ".join(f"{k}={v}" for k, v in sorted(priorities.items())) or "Không có"),
        "- Theo quy tắc: "
        + (", ".join(f"{k}={v}" for k, v in sorted(rules.items())) or "Không có"),
        "",
        "## Phát hiện",
    ]
    if not findings:
        lines.append("Không phát hiện nội dung phù hợp.")
    for index, finding in enumerate(findings, 1):
        lines.extend(_finding(index, finding))
    lines.extend(
        [
            "",
            "## Loại trừ",
            f"- Message IDs: {', '.join(map(str, sorted(context.excluded_ids))) or 'Không có'}",
        ]
    )
    lines.extend(_duplicates(result.duplicate_groups))
    lines.extend(
        [
            "",
            "## Tính toàn vẹn",
            f"- Rules hash: `{_escape(context.rules_hash)}`",
            f"- Pipeline version: `{_escape(context.pipeline_version)}`",
            f"- Run ID: `{_escape(context.run_id)}`",
        ]
    )
    return "\n".join(lines) + "\n"


def _finding(index: int, finding: Finding) -> list[str]:
    lines = [
        "",
        f"### {index}. [{_escape(finding.priority)}] {_escape(_truncate(finding.summary, 160))}",
        f"- Độ tin cậy: {finding.confidence:.2f}",
        "- Quy tắc: "
        + ", ".join(
            f"`{_escape(rule)}`" for rule in sorted(finding.matched_rule_ids or (finding.rule_id,))
        ),
        "- Bằng chứng:",
    ]
    lines.extend(f"  - {_escape(value)}" for value in sorted(finding.evidence))
    lines.append("- Nguồn:")
    lines.extend(
        f"  - {_source(ref)}"
        for ref in sorted(finding.source_refs, key=lambda ref: (ref.message_id, ref.link or ""))
    )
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
            lines.append(f"- {label}: " + "; ".join(_escape(value) for value in sorted(values)))
    if finding.exploitation_status:
        lines.append(f"- Khai thác: {_escape(finding.exploitation_status)}")
    return lines


def _duplicates(groups: tuple[DuplicateGroup, ...]) -> list[str]:
    lines = ["", "## Nhóm tin trùng"]
    if not groups:
        return [*lines, "Không có."]
    for group in sorted(groups, key=lambda item: item.canonical_message_id):
        lines.append(
            f"- Canonical {group.canonical_message_id}; trùng: {', '.join(map(str, sorted(group.duplicate_message_ids)))}"
        )
        lines.extend(
            f"  - {_source(ref)}"
            for ref in sorted(group.source_refs, key=lambda ref: (ref.message_id, ref.link or ""))
        )
    return lines


def _source(reference: SourceReference) -> str:
    label = f"Tin {reference.message_id}"
    return (
        label
        if reference.link is None
        else f"[{label}](<{reference.link.replace('>', '%3E').replace(chr(10), '')}>)"
    )


def _escape(value: str) -> str:
    return "".join(f"\\{char}" if char in r"\\`*_{}[]<>()#+!|" else char for char in value)


def _truncate(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: max(limit - 1, 0)] + "…"


_UNCERTAIN_MARKER = "uncertain identity — fail-open, requires review"


def _project_findings(findings: list[Finding], context: ReportContext) -> list[Finding]:
    """Decision-aware projection; only active when incidents.mode == "enforce".

    Shadow mode (and any finding without a linked decision) renders fully so
    reports stay byte-equivalent. Fail-open by contract: unknown or mixed
    linkages remain visible.
    """
    if context.incident_mode != "enforce" or not context.observation_decisions:
        return findings
    decisions = context.observation_decisions
    visible: list[Finding] = []
    for finding in findings:
        kinds = {
            decisions[reference.message_id].kind
            for reference in finding.source_refs
            if reference.message_id in decisions
        }
        if kinds == {"duplicate_observation"}:
            continue
        if kinds == {"authoritative_confirmation"}:
            visible.append(_confirmation_line(finding, decisions))
        elif kinds == {"material_update"}:
            visible.append(_delta_only(finding, decisions))
        elif kinds == {"uncertain"}:
            visible.append(_mark_uncertain(finding))
        else:
            visible.append(finding)
    return visible


def _linked_decisions(
    finding: Finding, decisions: Mapping[int, IncidentDecision]
) -> list[IncidentDecision]:
    return [
        decisions[reference.message_id]
        for reference in finding.source_refs
        if reference.message_id in decisions
    ]


def _incident_reference(finding: Finding, decisions: Mapping[int, IncidentDecision]) -> str:
    for decision in _linked_decisions(finding, decisions):
        if decision.incident_id is not None:
            return decision.incident_id
    return "unknown"


def _confirmation_line(finding: Finding, decisions: Mapping[int, IncidentDecision]) -> Finding:
    """One concise line for an authoritative no-delta confirmation."""
    incident_id = _incident_reference(finding, decisions)
    return replace(
        finding,
        summary=f"Xác nhận chính thức cho sự việc {incident_id}.",
        evidence=(),
        uncertainty=(),
        recommended_actions=(),
        cves=(),
        cvss=(),
        exploitation_status=None,
        affected_products=(),
        platforms=(),
        regions=(),
        targets=(),
        malware_or_actor=(),
    )


def _delta_only(finding: Finding, decisions: Mapping[int, IncidentDecision]) -> Finding:
    """Keep only material facts plus the incident reference."""
    material_values: list[str] = []
    seen: set[str] = set()
    for decision in _linked_decisions(finding, decisions):
        for fact in decision.material_facts:
            if fact.value not in seen:
                seen.add(fact.value)
                material_values.append(fact.value)
    kept = [
        value
        for value in finding.evidence
        if any(material in value or value in material for material in material_values)
    ]
    evidence = tuple(kept) if kept else tuple(material_values)
    incident_id = _incident_reference(finding, decisions)
    return replace(
        finding,
        summary=f"{finding.summary} · cập nhật sự việc {incident_id}",
        evidence=evidence,
        uncertainty=(),
        recommended_actions=(),
        cves=(),
        cvss=(),
        exploitation_status=None,
        affected_products=(),
        platforms=(),
        regions=(),
        targets=(),
        malware_or_actor=(),
    )


def _mark_uncertain(finding: Finding) -> Finding:
    """Uncertain identity always stays visible with an explicit marker."""
    if _UNCERTAIN_MARKER in finding.uncertainty:
        return finding
    return replace(finding, uncertainty=(*finding.uncertainty, _UNCERTAIN_MARKER))


def _filename(local_time: datetime, ids: tuple[int, ...]) -> str:
    suffix = "ids-none" if not ids else f"ids-{min(ids)}-{max(ids)}"
    return f"mti-digest_{local_time:%Y-%m-%d_%H%M}_{suffix}.md"
