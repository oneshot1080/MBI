"""Markdown report adapter over the stable report contract."""

from mti_digest.report import ReportContext, RenderedReport, render_report


class MarkdownReportAdapter:
    """Render the existing audit report without exposing it as application wiring."""

    def render(self, result, context: ReportContext) -> RenderedReport:
        return render_report(result, context)
