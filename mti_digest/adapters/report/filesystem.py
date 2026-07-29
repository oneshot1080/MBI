"""Filesystem report artifact adapter."""

from pathlib import Path

from mti_digest.domain.models import RenderedReport


class FilesystemReportAdapter:
    """Persist reports and enforce the configured retention boundary."""

    def __init__(self, report_dir: Path, *, retention_days: int = 30) -> None:
        self.report_dir = report_dir
        self.retention_days = retention_days

    def write(self, report: RenderedReport) -> Path:
        self.report_dir.mkdir(parents=True, exist_ok=True)
        path = self.report_dir / report.filename
        path.write_text(report.markdown, encoding="utf-8")
        self.prune()
        return path

    def prune(self) -> None:
        cutoff = __import__("time").time() - self.retention_days * 86400
        for path in self.report_dir.glob("mti-digest_*.md"):
            if path.stat().st_mtime < cutoff:
                path.unlink()
