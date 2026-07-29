"""Markdown report adapter over the stable report contract."""

from mti_digest.domain.models import AnalysisResult, RenderedReport, ReportContext
from mti_digest.report import render_report


class MarkdownReportAdapter:
    """Render the existing audit report without exposing it as application wiring."""

    def render(self, result: AnalysisResult, context: ReportContext) -> RenderedReport:
        return render_report(result, context)
