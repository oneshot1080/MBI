import os
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mbi.adapters.report.markdown import MarkdownReportAdapter
from mbi.domain.incidents import IncidentCounts, IncidentDecision, ObservationFact
from mbi.domain.models import (
    AnalysisResult,
    DuplicateGroup,
    Finding,
    ReportContext,
    SourceReference,
)


def sample_context(**overrides):
    values = {
        "processed_ids": (12547, 12548, 12549),
        "excluded_ids": (12549,),
        "local_time": datetime(2026, 7, 20, 15, 0, tzinfo=ZoneInfo("Asia/Ho_Chi_Minh")),
        "timezone": ZoneInfo("Asia/Ho_Chi_Minh"),
        "rules_hash": "a" * 64,
        "pipeline_version": "0.1.0",
        "run_id": "run-20260720-1500",
        "priority_ranks": {"critical": 0, "high": 1, "medium": 2, "low": 3},
        "telegram_max_length": 4000,
    }
    values.update(overrides)
    return ReportContext(**values)


def sample_result():
    return AnalysisResult(
        summary="Đã xác minh <rủi ro> trong bản tin.",
        findings=(
            Finding(
                "malware",
                "low",
                "Zulu *title*",
                ("Chi tiết <không tin cậy>.",),
                (SourceReference(12548, "https://t.me/mti/12548"),),
            ),
            Finding(
                "vulnerability",
                "high",
                "Alpha CVE-2026-1234",
                ("CVE-2026-1234 ảnh hưởng sản phẩm.",),
                (SourceReference(12547, "https://t.me/mti/12547"),),
            ),
        ),
        duplicate_groups=(
            DuplicateGroup(
                12547,
                (12548,),
                (
                    SourceReference(12548, "https://t.me/mti/12548"),
                    SourceReference(12547, "https://t.me/mti/12547"),
                ),
            ),
        ),
    )


def test_render_report_contains_overview_evidence_and_sources():
    report = MarkdownReportAdapter().render(sample_result(), sample_context())

    assert report.summary.startswith("MTI Digest · 15:00 20/07/2026")
    assert "Đã đọc: 3 tin · Findings: 2" in report.summary
    assert "&lt;rủi ro&gt;" in report.summary
    assert "## Tổng quan" in report.markdown
    assert "CVE-2026-1234" in report.markdown
    assert "https://t.me/mti/12547" in report.markdown
    assert "Rules hash:" in report.markdown
    assert report.filename == "mti-digest_2026-07-20_1500_ids-12547-12549.md"
    assert report.run_id == "run-20260720-1500"


def test_zero_findings_still_produces_summary_and_markdown():
    report = MarkdownReportAdapter().render(
        AnalysisResult((), "Không có phát hiện."),
        sample_context(processed_ids=(1, 2), excluded_ids=()),
    )

    assert "không phát hiện nội dung phù hợp" in report.summary
    assert "Findings: 0" in report.markdown


def test_rendering_escapes_markdown_and_sorts_findings_deterministically():
    report = MarkdownReportAdapter().render(sample_result(), sample_context())

    assert "Zulu \\*title\\*" in report.markdown
    assert report.markdown.index("Alpha CVE-2026-1234") < report.markdown.index("Zulu \\*title\\*")
    assert report.markdown.index("Tin 12547") < report.markdown.index("Tin 12548")


def test_long_summary_is_html_escaped_truncated_and_bounded_for_telegram():
    report = MarkdownReportAdapter().render(
        AnalysisResult((), "<b>" + "x" * 500),
        sample_context(telegram_max_length=180),
    )

    assert len(report.summary) <= 180
    assert "&lt;b&gt;" in report.summary
    assert report.summary.endswith("…")


def test_long_finding_title_is_truncated_in_markdown():
    report = MarkdownReportAdapter().render(
        AnalysisResult(
            (Finding("rule", "high", "A" * 300, ("evidence",), (SourceReference(1, None),)),),
            "Overview",
        ),
        sample_context(processed_ids=(1,), excluded_ids=()),
    )

    assert "A" * 200 not in report.markdown
    assert "…" in report.markdown


def test_equal_rank_findings_render_identically_regardless_of_input_order():
    first = Finding(
        "rule",
        "high",
        "Cùng tiêu đề",
        ("bằng chứng B", "bằng chứng C"),
        (SourceReference(7, "https://t.me/mti/b"), SourceReference(7, "https://t.me/mti/a")),
    )
    first_with_reversed_evidence = Finding(
        "rule",
        "high",
        "Cùng tiêu đề",
        ("bằng chứng C", "bằng chứng B"),
        (SourceReference(7, "https://t.me/mti/a"), SourceReference(7, "https://t.me/mti/b")),
    )
    second = Finding(
        "rule",
        "high",
        "Cùng tiêu đề",
        ("bằng chứng A",),
        (SourceReference(6, None),),
    )
    context = sample_context(processed_ids=(6, 7), excluded_ids=())

    forward = MarkdownReportAdapter().render(AnalysisResult((first, second), "Overview"), context)
    reverse = MarkdownReportAdapter().render(
        AnalysisResult((second, first_with_reversed_evidence), "Overview"), context
    )

    assert forward.markdown == reverse.markdown
    assert forward.markdown.index("bằng chứng A") < forward.markdown.index("bằng chứng B")
    assert forward.markdown.index("https://t.me/mti/a") < forward.markdown.index(
        "https://t.me/mti/b"
    )


def test_report_renders_structured_evidence_and_aggregate_accounting():
    finding = Finding(
        "vulnerability",
        "high",
        "Structured",
        ("proof",),
        (SourceReference(7, None),),
        confidence=0.9,
        matched_rule_ids=("popular-products", "vulnerability-high"),
        uncertainty=("CVSS unverified",),
        recommended_actions=("Patch",),
        cves=("CVE-2026-1",),
        cvss=("9.8",),
        exploitation_status="active",
        affected_products=("nginx",),
        platforms=("Linux",),
        regions=("Asia",),
        targets=("bank",),
        malware_or_actor=("Example",),
    )
    report = MarkdownReportAdapter().render(
        AnalysisResult((finding,), "Overview"), sample_context(processed_ids=(7,), excluded_ids=())
    )

    for value in (
        "Độ tin cậy: 0.90",
        "CVE-2026-1",
        "CVSS unverified",
        "Khuyến nghị: Patch",
        "Message IDs đã xử lý: 7",
        "Theo ưu tiên: high=1",
        "Theo quy tắc: popular-products=1, vulnerability-high=1",
    ):
        assert value in report.markdown
    assert "Ưu tiên: high: 1" in report.summary


def test_read_count_remains_complete_when_analyzer_excludes_messages():
    context = sample_context(processed_ids=(7,), excluded_ids=(8,), read_ids=(7, 8))
    report = MarkdownReportAdapter().render(
        AnalysisResult((), "Overview", processed_message_ids=(7,), excluded_message_ids=(8,)),
        context,
    )

    assert "Đã đọc: 2 tin" in report.summary
    assert "Đã xử lý: 1" in report.markdown
    assert "Loại trừ: 1" in report.markdown
    assert report.filename.endswith("ids-7-8.md")


def _duplicate_context() -> ReportContext:
    decision = IncidentDecision(
        kind="duplicate_observation",
        incident_id="inc-000042",
        candidate_ids=("inc-000042",),
        reason_codes=("identity_match", "no_material_delta"),
        identity_confidence=1.0,
        material_facts=(),
    )
    return sample_context(
        processed_ids=(42,),
        excluded_ids=(),
        incident_decisions=(decision,),
        incident_counts=IncidentCounts(
            input_messages=1, codex_analyzed=1, duplicate_observations=1
        ),
        incident_mode="enforce",
        observation_decisions={42: decision},
    )


def _duplicate_result() -> AnalysisResult:
    return AnalysisResult(
        (
            Finding(
                "breach",
                "high",
                "Repeated incident body",
                ("Repeated incident body detail",),
                (SourceReference(42, None),),
            ),
        ),
        "Overview",
        processed_message_ids=(42,),
    )


def test_shadow_mode_renders_duplicates_fully_despite_decisions():
    report = MarkdownReportAdapter().render(_duplicate_result(), sample_context())
    assert "Repeated incident body" in report.markdown
    assert report.counters == IncidentCounts()


def test_enforce_mode_suppresses_duplicate_finding_body_but_keeps_counters():
    report = MarkdownReportAdapter().render(_duplicate_result(), _duplicate_context())
    assert "Repeated incident body" not in report.markdown
    assert "Không phát hiện nội dung phù hợp." in report.markdown
    assert report.counters.duplicate_observations == 1
    assert report.counters.input_messages == 1


def test_enforce_mode_renders_authoritative_confirmation_as_one_line():
    decision = IncidentDecision(
        kind="authoritative_confirmation",
        incident_id="inc-000042",
        candidate_ids=("inc-000042",),
        reason_codes=("authoritative_source", "no_material_delta"),
        identity_confidence=1.0,
        material_facts=(),
    )
    context = sample_context(
        processed_ids=(42,),
        excluded_ids=(),
        incident_decisions=(decision,),
        incident_counts=IncidentCounts(
            input_messages=1, codex_analyzed=1, authoritative_confirmations=1
        ),
        incident_mode="enforce",
        observation_decisions={42: decision},
    )
    report = MarkdownReportAdapter().render(_duplicate_result(), context)
    assert "Repeated incident body" not in report.markdown
    assert "inc-000042" in report.markdown
    assert report.counters.authoritative_confirmations == 1


def test_prune_old_runs(tmp_path):
    import os
    import time

    from mbi.adapters.report.filesystem import FilesystemReportAdapter

    adapter = FilesystemReportAdapter(tmp_path, retention_days=30)
    runs_dir = tmp_path / ".runs"
    old_dir = runs_dir / "mti-old"
    old_dir.mkdir(parents=True)
    old_file = old_dir / "input.json"
    old_file.write_text("{}", encoding="utf-8")
    new_dir = runs_dir / "mti-new"
    new_dir.mkdir(parents=True)
    new_file = new_dir / "input.json"
    new_file.write_text("{}", encoding="utf-8")
    fresh_report = tmp_path / "mti-digest_new.md"
    fresh_report.write_text("new", encoding="utf-8")

    old_mtime = time.time() - 31 * 86400
    os.utime(old_file, (old_mtime, old_mtime))
    os.utime(old_dir, (old_mtime, old_mtime))

    adapter.prune()

    assert not old_dir.exists()
    assert fresh_report.exists()
    assert new_file.exists()


@pytest.mark.skipif(os.name == "nt", reason="symlink cần quyền đặc biệt trên Windows")
def test_prune_removes_symlinks_but_keeps_external_targets(tmp_path):
    import time

    from mbi.adapters.report.filesystem import FilesystemReportAdapter

    report_dir = tmp_path / "reports"
    runs_dir = report_dir / ".runs"
    runs_dir.mkdir(parents=True)
    adapter = FilesystemReportAdapter(report_dir, retention_days=30)

    external_dir = tmp_path / "external"
    external_dir.mkdir()
    external_keep = external_dir / "keep.txt"
    external_keep.write_text("keep", encoding="utf-8")
    external_md = tmp_path / "external-target.md"
    external_md.write_text("keep", encoding="utf-8")

    dir_link = runs_dir / "mti-old-link"
    md_link = report_dir / "link-old.md"
    try:
        dir_link.symlink_to(external_dir, target_is_directory=True)
        md_link.symlink_to(external_md)
    except OSError:
        pytest.skip("không tạo được symlink trên môi trường này")

    old_mtime = time.time() - 31 * 86400
    os.utime(external_keep, (old_mtime, old_mtime))
    os.utime(external_dir, (old_mtime, old_mtime))
    os.utime(external_md, (old_mtime, old_mtime))
    try:
        os.utime(dir_link, (old_mtime, old_mtime), follow_symlinks=False)
        os.utime(md_link, (old_mtime, old_mtime), follow_symlinks=False)
    except OSError:
        pass

    adapter.prune()

    assert not os.path.lexists(dir_link)
    assert not os.path.lexists(md_link)
    assert external_dir.exists()
    assert external_keep.exists()
    assert external_md.exists()


def test_prune_removes_old_md_regardless_of_prefix_and_keeps_fresh(tmp_path):
    import time

    from mbi.adapters.report.filesystem import FilesystemReportAdapter

    adapter = FilesystemReportAdapter(tmp_path, retention_days=30)
    old_notes = tmp_path / "notes-old.md"
    old_digest = tmp_path / "mti-digest_old.md"
    fresh_readme = tmp_path / "README.md"
    old_notes.write_text("old", encoding="utf-8")
    old_digest.write_text("old", encoding="utf-8")
    fresh_readme.write_text("new", encoding="utf-8")

    old_mtime = time.time() - 31 * 86400
    os.utime(old_notes, (old_mtime, old_mtime))
    os.utime(old_digest, (old_mtime, old_mtime))

    adapter.prune()

    assert not old_notes.exists()
    assert not old_digest.exists()
    assert fresh_readme.exists()


def test_enforce_mode_keeps_only_material_delta_with_incident_reference():
    decision = IncidentDecision(
        kind="material_update",
        incident_id="inc-000042",
        candidate_ids=("inc-000042",),
        reason_codes=("identity_match",),
        identity_confidence=1.0,
        material_facts=(
            ObservationFact(
                "exfiltration_leak", "200 GB exfiltrated", "confirmed", ("message:42",)
            ),
        ),
    )
    context = sample_context(
        processed_ids=(42,),
        excluded_ids=(),
        incident_decisions=(decision,),
        incident_counts=IncidentCounts(input_messages=1, codex_analyzed=1, material_updates=1),
        incident_mode="enforce",
        observation_decisions={42: decision},
    )
    result = AnalysisResult(
        (
            Finding(
                "breach",
                "high",
                "Incident delta finding",
                ("Previously reported background", "200 GB exfiltrated"),
                (SourceReference(42, None),),
            ),
        ),
        "Overview",
        processed_message_ids=(42,),
    )
    report = MarkdownReportAdapter().render(result, context)
    assert "200 GB exfiltrated" in report.markdown
    assert "Previously reported background" not in report.markdown
    assert "inc-000042" in report.markdown
