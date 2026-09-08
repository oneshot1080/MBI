"""Filesystem report artifact adapter."""

from pathlib import Path

from mbi.domain.models import RenderedReport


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
        import shutil
        import time
        cutoff = time.time() - self.retention_days * 86400
        for path in self.report_dir.glob("*.md"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                continue
        runs_dir = self.report_dir / ".runs"
        if runs_dir.is_dir():
            for child in runs_dir.iterdir():
                try:
                    if child.stat().st_mtime < cutoff:
                        if child.is_dir() and not child.is_symlink():
                            shutil.rmtree(child, ignore_errors=True)
                        else:
                            child.unlink(missing_ok=True)
                except OSError:
                    continue
