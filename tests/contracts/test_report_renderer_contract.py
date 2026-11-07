from datetime import datetime
from zoneinfo import ZoneInfo

from mbi.adapters.report.markdown import MarkdownReportAdapter
from mbi.domain.models import AnalysisResult, RenderedReport, ReportContext


def test_renderer_returns_domain_report_without_provider_types():
    context = ReportContext(
        (), (), datetime.now(ZoneInfo("UTC")), ZoneInfo("UTC"), "hash", "v1", "run", {}
    )
    result = MarkdownReportAdapter().render(AnalysisResult((), "summary"), context)
    assert isinstance(result, RenderedReport)
