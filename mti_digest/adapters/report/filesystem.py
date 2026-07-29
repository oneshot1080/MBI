"""Filesystem report artifact adapter."""

from pathlib import Path

from mti_digest.domain.models import RenderedReport


class FilesystemReportAdapter:
    def __init__(self, report_dir: Path) -> None:
        self.report_dir = report_dir

    def write(self, report: RenderedReport) -> Path:
        self.report_dir.mkdir(parents=True, exist_ok=True)
        path = self.report_dir / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        return path
