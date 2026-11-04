"""Report generator package for MBI Admin Console."""

from ui._lib.report_generator.ai_adapters import (
    BaseCliDraftingAdapter,
    BaseDraftingAdapter,
    ReportDraftingPort,
)
from ui._lib.report_generator.contracts import (
    CveItem,
    ExtractedImage,
    MalwareReportData,
    ReportType,
    ScrapedArticle,
    Severity,
    VulnerabilityReportData,
)

__all__ = [
    "BaseCliDraftingAdapter",
    "BaseDraftingAdapter",
    "CveItem",
    "ExtractedImage",
    "MalwareReportData",
    "ReportDraftingPort",
    "ReportType",
    "ScrapedArticle",
    "Severity",
    "VulnerabilityReportData",
]
